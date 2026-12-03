"""3D Slicer module: CT external contour for research use in DermaDose."""

import hashlib
import json
import tempfile
from contextlib import contextmanager
from vtk.util.numpy_support import vtk_to_numpy
from pathlib import Path

import numpy as np
import qt
import slicer
import vtk
from scipy import ndimage
from slicer.ScriptedLoadableModule import (
    ScriptedLoadableModule,
    ScriptedLoadableModuleLogic,
    ScriptedLoadableModuleTest,
    ScriptedLoadableModuleWidget,
)


MODULE_VERSION = "1.9.0-suavizado"
DEFAULT_SMOOTHING_FACTOR = 0.5

import sys
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from surface_processing import surface_quality, clean_surface, valid_surface, simplify_surface, write_stl_checked


def estimate_chest_anchor(hu, ijk_to_ras):
    """Estimate a bilateral pulmonary midpoint from enclosed low-HU volumes."""
    hu = np.asarray(hu)
    affine = np.asarray(ijk_to_ras, dtype=float)
    if hu.ndim != 3 or affine.shape != (4, 4) or min(hu.shape) < 8:
        return {}, "volumen no compatible"
    # Reduce memory and computation for a coarse anatomical reference.
    labels, count = ndimage.label(hu[::2, ::2, ::2] < -500)
    if count < 2:
        return {}, "sin dos regiones aéreas separadas"
    boundary = set()
    for axis in range(3):
        for index in (0, -1):
            boundary.update(np.unique(np.take(labels, index, axis=axis)))
    sizes = np.bincount(labels.ravel())
    voxel_ml = abs(np.linalg.det(affine[:3, :3])) * 8 / 1000
    ids = sorted((i for i in range(1, count + 1)
                  if i not in boundary and 200 <= sizes[i] * voxel_ml <= 6000),
                 key=lambda i: sizes[i], reverse=True)[:2]
    if len(ids) != 2:
        return {}, "pulmones bilaterales cerrados no identificados"
    centers = ndimage.center_of_mass(labels, labels, ids)
    ras = np.asarray([(affine @ [2*i, 2*j, 2*k, 1])[:3] for k, j, i in centers])
    dx, dy, dz = np.abs(ras[0] - ras[1])
    if not (70 <= dx <= 280 and dy < 75 and dz < 90):
        return {}, "regiones aéreas sin disposición pulmonar bilateral plausible"
    return {"chest": ras.mean(axis=0).tolist()}, "midpoint_of_bilateral_enclosed_low_HU_regions"


class DermaDoseSurface(ScriptedLoadableModule):
    def __init__(self, parent):
        super().__init__(parent)
        parent.title = "DermaDose Surface"
        parent.categories = ["DermaDose"]
        parent.contributors = ["DermaDose"]
        parent.helpText = (
            "Extract an external CT contour, inspect it, and export a RAS/mm STL "
            f"with an audit JSON. Version {MODULE_VERSION}. This is not a skin-layer segmentation."
        )


class DermaDoseSurfaceWidget(ScriptedLoadableModuleWidget):
    def setup(self):
        super().setup()
        self.logic = DermaDoseSurfaceLogic()
        form = qt.QFormLayout()
        self.layout.addLayout(form)

        self.volume = slicer.qMRMLNodeComboBox()
        self.volume.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        self.volume.noneEnabled = True
        self.volume.addEnabled = False
        self.volume.removeEnabled = False
        self.volume.setMRMLScene(slicer.mrmlScene)
        form.addRow("TC (volumen):", self.volume)
        form.addRow(qt.QLabel(f"DermaDose Surface {MODULE_VERSION}"))
        modulePath = qt.QLineEdit(str(Path(__file__).resolve()))
        modulePath.readOnly = True
        form.addRow("Archivo cargado:", modulePath)

        self.threshold = qt.QDoubleSpinBox()
        self.threshold.minimum = -1500
        self.threshold.maximum = 3000
        self.threshold.value = -350
        self.threshold.suffix = " HU"
        self.threshold.toolTip = "Umbral inicial orientativo; revise el contorno en los cortes."
        form.addRow("Umbral mínimo:", self.threshold)

        self.targetTriangles = qt.QSpinBox()
        self.targetTriangles.minimum = 100000
        self.targetTriangles.maximum = 300000
        self.targetTriangles.singleStep = 10000
        self.targetTriangles.value = 150000
        self.targetTriangles.toolTip = "En Velocidad, si falla el objetivo inicial, se prueba con 100 000 caras más."
        self.targetTriangles.connect("valueChanged(int)", self.onTargetChanged)
        form.addRow("Referencia de triángulos:", self.targetTriangles)
        form.addRow(qt.QLabel("Selección automática entre 100 000 y 200 000 caras."))
        self.maxDeviation = qt.QDoubleSpinBox()
        self.maxDeviation.minimum = 0.05
        self.maxDeviation.maximum = 5.0
        self.maxDeviation.singleStep = 0.1
        self.maxDeviation.decimals = 2
        self.maxDeviation.value = 1.0
        self.maxDeviation.suffix = " mm"
        self.maxDeviation.toolTip = "Máxima desviación muestreada admitida respecto al original. No certifica la precisión de PSD."
        self.maxDeviation.connect("valueChanged(double)", self.onDeviationChanged)
        form.addRow("Tolerancia de superficie:", self.maxDeviation)
        self.priority = qt.QComboBox()
        self.priority.addItems(["Velocidad", "Menos triángulos"])
        self.priority.toolTip = "Velocidad acepta la primera reducción validada. Menos triángulos explora más alternativas y tarda más."
        self.priority.connect("currentIndexChanged(int)", self.onPriorityChanged)
        form.addRow("Prioridad:", self.priority)

        self.extractButton = qt.QPushButton("Extraer superficie")
        self.extractButton.connect("clicked()", self.onExtract)
        form.addRow(self.extractButton)
        self.cancelButton = qt.QPushButton("Cancelar proceso")
        self.cancelButton.enabled = False
        self.cancelButton.connect("clicked()", self.onCancelExtraction)
        form.addRow(self.cancelButton)
        self.progressLabel = qt.QLabel("Listo para extraer")
        form.addRow("Estado:", self.progressLabel)
        self._worker = None
        self._job = None

        self.editButton = qt.QPushButton("Abrir Segment Editor para corregir")
        self.editButton.connect("clicked()", self.onEdit)
        form.addRow(self.editButton)

        self.smoothing = qt.QDoubleSpinBox()
        self.smoothing.minimum = 0.0
        self.smoothing.maximum = 1.0
        self.smoothing.singleStep = 0.1
        self.smoothing.decimals = 2
        self.smoothing.value = DEFAULT_SMOOTHING_FACTOR
        self.smoothing.toolTip = ("Quita los escalones de vóxel del contorno (filtro windowed-sinc, el mismo que usa "
                                  "Slicer al crear superficies). Aplicar suavizado actúa sobre la malla ya reducida, sin cambiar "
                                  "sus caras, y parte siempre de la malla sin suavizar; 0 la restaura. La desviación "
                                  "queda en el informe y en el JSON.")
        self.smoothing.connect("valueChanged(double)", self.onSmoothingChanged)
        form.addRow("Suavizado de superficie:", self.smoothing)
        self.smoothButton = qt.QPushButton("Aplicar suavizado")
        self.smoothButton.toolTip = "Suaviza la malla reducida con el factor indicado (unos segundos; mismas caras)."
        self.smoothButton.connect("clicked()", self.onSmooth)
        form.addRow(self.smoothButton)

        self.qaButton = qt.QPushButton("Revisar malla")
        self.qaButton.connect("clicked()", self.onCheck)
        form.addRow(self.qaButton)

        self.report = qt.QPlainTextEdit()
        self.report.readOnly = True
        self.report.setMinimumHeight(130)
        form.addRow("Comprobación:", self.report)

        self.acknowledge = qt.QCheckBox(
            "He revisado contorno, mesa y cobertura del TC; acepto los avisos."
        )
        form.addRow(self.acknowledge)

        self.exportAnchor = qt.QCheckBox("Incluir registro TC → tablero al exportar STL")
        form.addRow(self.exportAnchor)
        self.anchorPanel = qt.QWidget()
        anchorForm = qt.QFormLayout(self.anchorPanel)
        form.addRow(self.anchorPanel)
        self.anchorPanel.hide()
        self.exportAnchor.connect("toggled(bool)", self.anchorPanel.setVisible)
        instruction = qt.QLabel("En el corte axial de hombros, pulsa Marcar y haz clic en el apoyo posterior de la línea media.")
        instruction.wordWrap = True
        anchorForm.addRow(instruction)
        self.anchorList = slicer.qMRMLNodeComboBox()
        self.anchorList.nodeTypes = ["vtkMRMLMarkupsFiducialNode"]
        self.anchorList.noneEnabled = True
        self.anchorList.addEnabled = False
        self.anchorList.removeEnabled = False
        self.anchorList.setMRMLScene(slicer.mrmlScene)
        self.anchorList.setCurrentNode(None)
        self.anchorNode = None
        self.anchorObservers = []
        mark = qt.QPushButton("Marcar en el TC")
        mark.connect("clicked()", self.onMarkAnchor)
        anchorForm.addRow(mark)
        anchorForm.addRow("Marca seleccionada", self.anchorList)
        self.tableInputs = []
        for label in ("Desplazamiento lateral (+ izquierda)", "Altura del apoyo sobre el tablero",
                      "Distancia desde cabecera hacia los pies al plano de hombros"):
            field = qt.QLineEdit()
            field.placeholderText = "mm"
            anchorForm.addRow(label, field)
            self.tableInputs.append(field)
        self.aligned = qt.QCheckBox("Confirmo el modelo supino, cabeza primero y alineado con el tablero")
        anchorForm.addRow(self.aligned)
        self.anchorPreview = qt.QLabel()
        self.anchorPreview.wordWrap = True
        anchorForm.addRow(self.anchorPreview)
        self.anchorList.connect("currentNodeChanged(vtkMRMLNode*)", self.observeAnchor)
        for field in self.tableInputs:
            field.connect("textChanged(QString)", self.refreshAnchor)
        self.refreshAnchor()
        self.exportButton = qt.QPushButton("Exportar STL y metadatos")
        self.exportButton.connect("clicked()", self.onExport)
        self.exportAnchor.connect("toggled(bool)", lambda enabled: self.exportButton.setText(
            "Exportar STL y registro" if enabled else "Exportar STL y metadatos"))
        form.addRow(self.exportButton)
        self.pairButton = qt.QPushButton("Exportar comparación 150 000 / 300 000")
        self.pairButton.connect("clicked()", self.onExportPair)
        form.addRow(self.pairButton)
        self._pairJob = False
        self._reviewJob = False
        self._smoothJob = False
        self.poseButton = qt.QPushButton("Leer posición del TC")
        self.poseButton.connect("clicked()", self.onReadPosition)
        form.addRow(self.poseButton)
        self.rdsrPoseButton = qt.QPushButton("Leer posición de un RDSR…")
        self.rdsrPoseButton.connect("clicked()", self.onLoadRDSRPosition)
        form.addRow(self.rdsrPoseButton)
        self.poseReport = qt.QPlainTextEdit()
        self.poseReport.readOnly = True
        self.poseReport.setMinimumHeight(95)
        self.poseReport.plainText = "Posición TC/RDSR todavía no leída."
        form.addRow("Posición del paciente:", self.poseReport)
        self.layout.addStretch(1)
        self._reviewedKey = None


    def onMarkAnchor(self):
        volume = self.volume.currentNode()
        if not volume:
            slicer.util.errorDisplay("Selecciona primero el TC.")
            return
        node = self.anchorList.currentNode()
        if (not node or node.GetNumberOfControlPoints() or
                node.GetNodeReferenceID("DermaDoseAnchorVolume") != volume.GetID()):
            node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "Anclaje de hombros")
            node.SetNodeReferenceID("DermaDoseAnchorVolume", volume.GetID())
            self.anchorList.setCurrentNode(node)
        slicer.util.setSliceViewerLayers(background=volume)
        selection = slicer.app.applicationLogic().GetSelectionNode()
        selection.SetReferenceActivePlaceNodeClassName(node.GetClassName())
        selection.SetActivePlaceNodeID(node.GetID())
        interaction = slicer.app.applicationLogic().GetInteractionNode()
        interaction.SetPlaceModePersistence(0)
        interaction.SetCurrentInteractionMode(interaction.Place)

    def observeAnchor(self, node):
        if self.anchorNode is not None:
            for tag in self.anchorObservers:
                self.anchorNode.RemoveObserver(tag)
        self.anchorNode = node
        self.anchorObservers = []
        if node is not None:
            for event in (node.PointModifiedEvent, node.PointPositionDefinedEvent, node.PointRemovedEvent):
                self.anchorObservers.append(node.AddObserver(event, self.refreshAnchor))
        self.refreshAnchor()

    def refreshAnchor(self, *args):
        node = self.anchorNode
        parts = []
        if node and node.GetNumberOfControlPoints() == 1 and node.GetNthControlPointPositionStatus(0) == node.PositionDefined:
            x, y, z = self.anchorRAS(node)
            parts.append(f"TC (LPS): ({-x:.1f}, {-y:.1f}, {z:.1f}) mm")
        else:
            parts.append("TC: selecciona o coloca un único punto.")
        try:
            values = make_anchor_registration([0, 0, 0], [field.text for field in self.tableInputs])["anchor_table_mm"]
            parts.append("Tablero: (" + ", ".join(f"{v:g}" for v in values) + ") mm")
        except ValueError:
            parts.append("Tablero: completa las tres medidas en mm.")
        self.anchorPreview.setText("\n".join(parts))

    @staticmethod
    def anchorRAS(node):
        position = [0., 0., 0.]
        node.GetNthControlPointPositionWorld(0, position)
        return position

    def cleanup(self):
        self.observeAnchor(None)
        if self._worker is not None:
            self._worker.blockSignals(True)
            self._worker.kill()
            self._worker.waitForFinished(3000)
        if self._job is not None:
            self._job.cleanup()

    def _extractionControls(self, running):
        for control in (self.extractButton, self.editButton, self.qaButton, self.exportButton, self.pairButton,
                        self.poseButton, self.rdsrPoseButton, self.targetTriangles, self.maxDeviation, self.priority, self.volume, self.threshold, self.smoothing, self.smoothButton, self.acknowledge):
            control.setEnabled(not running)
        self.cancelButton.enabled = running

    def onCancelExtraction(self):
        if self._worker is not None:
            self._cancelled = True
            self.progressLabel.text = "Cancelando…"
            self._worker.kill()

    def _readWorker(self):
        if self._worker is not None:
            text = self._worker.readAllStandardOutput().data().decode('utf-8', errors='replace')
            self._workerLog += text
            self.report.plainText = self._workerLog[-12000:]
            if text.strip():
                self.progressLabel.text = text.strip().splitlines()[-1]

    def _finishWorker(self, exitCode, exitStatus):
        try:
            self._readWorker()
            if self._cancelled:
                self.progressLabel.text = "Proceso cancelado; se conserva el resultado anterior."
                return
            if exitCode != 0:
                raise RuntimeError("Falló el proceso:\n" + self._workerLog[-4000:])
            volume = self._jobVolume
            if (volume.GetScene() is None or volume.GetImageData() is None
                    or volume.GetMTime() != self._jobVolumeMTime
                    or volume.GetImageData().GetMTime() != self._jobImageMTime):
                raise ValueError("El TC cambió durante la extracción. Vuelva a extraer.")
            if self._pairJob:
                self.progressLabel.text = "Comparación exportada. La PSD todavía no se ha comparado."
                slicer.util.infoDisplay("Exportadas mallas 150k y 300k desde el mismo original en " + self._pairDestination)
                return
            if self._smoothJob:
                if self.logic.surfaceKey() != self._smoothSourceKey:
                    raise ValueError("La segmentación cambió durante el suavizado; vuelva a aplicarlo.")
                self.logic.installSmoothed(Path(self._job.name))
            elif self._reviewJob:
                if self.logic.surfaceKey() != self._reviewSourceKey:
                    raise ValueError("La segmentación cambió durante la optimización; vuelva a revisarla.")
                reader = vtk.vtkXMLPolyDataReader()
                reader.SetFileName(str(Path(self._job.name)/'surface.vtp'))
                reader.Update()
                self.logic._preparedPoly = vtk.vtkPolyData()
                self.logic._preparedPoly.DeepCopy(reader.GetOutput())
                self.logic.decimation = json.loads((Path(self._job.name)/'result.json').read_text(encoding='utf-8'))
                self.logic._preparedKey = self._reviewSourceKey
                self.logic._rememberUnsmoothed()
            else:
                self.logic.installExtraction(Path(self._job.name), volume, self._jobThreshold)
            result = self.logic.inspect()
            self.logic.showPreview()
            self._reviewedKey = self.logic._preparedKey
            self.report.plainText = self._summaryText(result)
            self.onReadPosition()
            self.progressLabel.text = ("Suavizado aplicado. Revise la malla y exporte." if self._smoothJob
                                       else "Superficie preparada. Suavícela si hace falta, revísela y exporte.")
        except Exception as exc:
            self.progressLabel.text = "El proceso no se completó."
            slicer.util.errorDisplay(str(exc))
        finally:
            self._worker.deleteLater()
            self._worker = None
            self._pairJob = False
            self._reviewJob = False
            self._smoothJob = False
            self._job.cleanup()
            self._job = None
            self._extractionControls(False)

    def _workerError(self, error):
        if self._worker is not None and error == qt.QProcess.FailedToStart:
            self._workerLog += '\nNo se pudo iniciar PythonSlicer: ' + self._worker.errorString()
            self._finishWorker(-1, 1)

    @contextmanager
    def busy(self):
        controls = (self.extractButton, self.editButton, self.qaButton, self.exportButton, self.pairButton,
                    self.poseButton, self.rdsrPoseButton, self.targetTriangles, self.maxDeviation, self.priority, self.volume, self.threshold, self.acknowledge)
        self._reviewedKey = None
        self.acknowledge.checked = False
        for control in controls:
            control.setEnabled(False)
        slicer.util.mainWindow().setCursor(qt.Qt.WaitCursor)
        slicer.app.processEvents()
        try:
            yield
        finally:
            slicer.util.mainWindow().unsetCursor()
            for control in controls:
                control.setEnabled(True)

    def onReadPosition(self):
        try:
            from patient_position import describe, read_ct_volume
            volume = self.volume.currentNode() or self.logic.volumeNode
            if volume is None:
                raise ValueError("Seleccione el TC.")
            ct = read_ct_volume(volume)
            self.poseReport.plainText = describe(ct, self.logic.rdsrPose)
        except Exception as exc:
            self.poseReport.plainText = str(exc)

    def onLoadRDSRPosition(self):
        path = qt.QFileDialog.getOpenFileName(
            slicer.util.mainWindow(), "Seleccionar RDSR", "", "DICOM (*.dcm);;Todos (*)")
        if not path:
            return
        try:
            from patient_position import read_rdsr_file
            self.logic.rdsrPose = read_rdsr_file(str(path))
            self.onReadPosition()
        except Exception as exc:
            self.logic.rdsrPose = None
            self.poseReport.plainText = str(exc)

    def onPriorityChanged(self, index):
        self.logic.optimizationMode = "fast" if int(index) == 0 else "compact"
        self._reviewedKey = None
        self.acknowledge.checked = False
        self.report.plainText = "Prioridad cambiada. Pulse Revisar malla para actualizar."

    def onDeviationChanged(self, value):
        self.logic.maxDeviationMm = float(value)
        self._reviewedKey = None
        self.acknowledge.checked = False
        self.report.plainText = "Tolerancia cambiada. Pulse Revisar malla para optimizar de nuevo."

    def _summaryText(self, result):
        info = self.logic.decimation
        stats = info.get('triangle_quality', {})
        reduction = 100*(1-result['triangles']/max(1,result['original_triangles']))
        status = "Lista para exportar" if info.get('export_allowed') else "Necesita revisión: no hay reducción aceptable"
        return "\n".join([
            status,
            f"Original: {result['original_triangles']:,} caras → salida: {result['triangles']:,} caras",
            (f"Objetivo inicial: {info['target_triangles']:,}; aceptado: {info['selected_target_triangles']:,}"
             if info.get("export_allowed") else f"Objetivo inicial: {info['target_triangles']:,}; ningún candidato aceptado"),
            f"Reducción: {reduction:.1f}%; margen {info['minimum_triangles']:,}–{info['maximum_triangles']:,}",
            f"Desviación máxima muestreada: {info.get('max_vertex_surface_distance_mm',0):.3f} mm (límite {self.logic.maxDeviationMm:.2f} mm)",
            f"Cambio de volumen: {100*info.get('relative_volume_change',0):.2f}%",
            f"Caras muy alargadas: {100*stats.get('slender_face_fraction',0):.2f}%",
            f"Método seleccionado: {info['method']}",
            self._smoothingText(info.get('surface_smoothing') or {}),
            ("Prioridad: velocidad; alternativas adicionales solo si la reducción falla."
             if info.get('optimization_mode') == 'fast'
             else "Prioridad: menos triángulos entre las alternativas probadas."),
            *["AVISO: " + message for message in result['warnings']],
        ])

    @staticmethod
    def _smoothingText(smoothing):
        if not smoothing.get("applied"):
            return "Suavizado: no aplicado. Pulse Aplicar suavizado para quitar los escalones de vóxel."
        text = f"Suavizado: factor {smoothing.get('factor', 0):.2f}"
        if "max_deviation_from_unsmoothed_mm" in smoothing:
            text += (f"; desviación máxima respecto a la malla sin suavizar {smoothing['max_deviation_from_unsmoothed_mm']:.2f} mm,"
                     f" cambio de volumen {100*smoothing.get('relative_volume_change', 0):.2f}%")
        return text + "."

    def onSmooth(self):
        if self._worker is not None:
            return
        try:
            factor = float(self.smoothing.value)
            raw = self.logic.unsmoothedPrepared()
            executable = Path(slicer.app.applicationDirPath())/'PythonSlicer.exe'
            if not executable.exists():
                executable = executable.with_suffix('')
            if not executable.exists():
                raise FileNotFoundError("No se encuentra PythonSlicer.")
            self._job = tempfile.TemporaryDirectory(prefix='dermadose_smooth_')
            folder = Path(self._job.name)
            writer = vtk.vtkXMLPolyDataWriter()
            writer.SetCompressorTypeToNone()
            writer.EncodeAppendedDataOff()
            writer.SetFileName(str(folder/'raw_surface.vtp'))
            writer.SetInputData(raw)
            if not writer.Write() or writer.GetErrorCode():
                raise OSError("No se pudo preparar la malla para el suavizado.")
            (folder/'decimation.json').write_text(json.dumps(self.logic._unsmoothedDecimation), encoding='utf-8')
            job = dict(mode='smooth', smoothing_factor=factor)
            (folder/'job.json').write_text(json.dumps(job), encoding='utf-8')
            self.logic.smoothingFactor = factor
            self._smoothSourceKey = self.logic.surfaceKey()
            self._jobVolume = self.logic.volumeNode
            self._jobVolumeMTime = self._jobVolume.GetMTime()
            self._jobImageMTime = self._jobVolume.GetImageData().GetMTime()
            self._smoothJob = True
            self._cancelled = False
            self._workerLog = ''
            self._reviewedKey = None
            self.acknowledge.checked = False
            self._extractionControls(True)
            self._worker = qt.QProcess()
            self._worker.setProcessChannelMode(qt.QProcess.MergedChannels)
            self._worker.connect('readyReadStandardOutput()', self._readWorker)
            self._worker.connect('finished(int,QProcess::ExitStatus)', self._finishWorker)
            self._worker.connect('errorOccurred(QProcess::ProcessError)', self._workerError)
            self._worker.start(str(executable), ['-u', str(Path(__file__).with_name('surface_worker.py')), str(folder)])
        except Exception as exc:
            self._smoothJob = False
            self._extractionControls(False)
            if self._job is not None:
                self._job.cleanup()
                self._job = None
            slicer.util.errorDisplay(str(exc))

    def onSmoothingChanged(self, value):
        self.logic.smoothingFactor = float(value)
        self.acknowledge.checked = False
        self.report.plainText = "Factor cambiado. Pulse Aplicar suavizado para aplicarlo a la malla."

    def onTargetChanged(self, value):
        self.logic.targetTriangles = int(value)
        self.acknowledge.checked = False
        self.report.plainText = "Objetivo cambiado. Pulse Revisar malla para actualizar la vista previa."

    def onExtract(self):
        if self._worker is not None:
            return
        try:
            volume = self.volume.currentNode()
            if volume is None:
                volumes = slicer.util.getNodesByClass('vtkMRMLScalarVolumeNode')
                volumes = [v for v in volumes if v.GetImageData() is not None]
                if len(volumes) == 1:
                    volume = volumes[0]
                    self.volume.setCurrentNode(volume)
            if volume is None or volume.GetImageData() is None:
                raise ValueError("Seleccione el TC en el desplegable 'TC (volumen)'.")
            if volume.GetParentTransformNode():
                raise ValueError("Endurezca la transformación del TC antes de extraer.")
            values = slicer.util.arrayFromVolume(volume)
            if values.size > 160_000_000:
                raise ValueError("TC demasiado grande: recorte una ROI o remuestree antes de extraer.")
            executable = Path(slicer.app.applicationDirPath())/'PythonSlicer.exe'
            if not executable.exists():
                executable = Path(slicer.app.applicationDirPath())/'PythonSlicer'
            if not executable.exists():
                raise FileNotFoundError("No se encuentra PythonSlicer junto a la aplicación.")
            self._extractionControls(True)
            self.progressLabel.text = "Preparando el TC temporal…"
            slicer.app.processEvents()
            self._job = tempfile.TemporaryDirectory(prefix='dermadose_surface_')
            folder = Path(self._job.name)
            np.save(folder/'input.npy', values)
            matrix = vtk.vtkMatrix4x4()
            volume.GetIJKToRASMatrix(matrix)
            self._jobThreshold = float(self.threshold.value)
            job = dict(threshold_hu=self._jobThreshold, target_triangles=int(self.targetTriangles.value),
                       max_deviation_mm=float(self.maxDeviation.value), optimization_mode=self.logic.optimizationMode,
                       smoothing_factor=0.0,
                       ijk_to_ras=[[matrix.GetElement(i,j) for j in range(4)] for i in range(4)])
            (folder/'job.json').write_text(json.dumps(job), encoding='utf-8')
            self._jobVolume = volume
            self._jobVolumeMTime = volume.GetMTime()
            self._jobImageMTime = volume.GetImageData().GetMTime()
            self._cancelled = False
            self._workerLog = ''
            self._reviewedKey = None
            self.acknowledge.checked = False
            self._worker = qt.QProcess()
            self._worker.setProcessChannelMode(qt.QProcess.MergedChannels)
            self._worker.connect('readyReadStandardOutput()', self._readWorker)
            self._worker.connect('finished(int,QProcess::ExitStatus)', self._finishWorker)
            self._worker.connect('errorOccurred(QProcess::ProcessError)', self._workerError)
            self._worker.start(str(executable), ['-u', str(Path(__file__).with_name('surface_worker.py')), str(folder)])
        except Exception as exc:
            self._extractionControls(False)
            if self._job is not None:
                self._job.cleanup()
                self._job = None
            slicer.util.errorDisplay(str(exc))

    def onExportPair(self):
        if self._worker is not None:
            return
        try:
            source = self.logic._surface()
            if source.GetNumberOfPolys() < 300000:
                raise ValueError("El original tiene menos de 300 000 caras; no se subdividirá artificialmente.")
            destination = qt.QFileDialog.getExistingDirectory(
                slicer.util.mainWindow(), "Carpeta para comparar 150k / 300k")
            if not destination:
                return
            executable = Path(slicer.app.applicationDirPath())/'PythonSlicer.exe'
            if not executable.exists():
                executable = executable.with_suffix('')
            if not executable.exists():
                raise FileNotFoundError("No se encuentra PythonSlicer.")
            self._job = tempfile.TemporaryDirectory(prefix='dermadose_pair_')
            original_path = Path(self._job.name)/'original.vtp'
            writer = vtk.vtkXMLPolyDataWriter()
            writer.SetCompressorTypeToNone()
            writer.EncodeAppendedDataOff()
            writer.SetFileName(str(original_path))
            writer.SetInputData(source)
            if not writer.Write() or writer.GetErrorCode():
                raise OSError("No se pudo preparar el original.")
            self._jobVolume = self.logic.volumeNode
            self._jobVolumeMTime = self._jobVolume.GetMTime()
            self._jobImageMTime = self._jobVolume.GetImageData().GetMTime()
            self._pairDestination = str(destination)
            self._pairJob = True
            self._cancelled = False
            self._workerLog = ''
            self._extractionControls(True)
            self._worker = qt.QProcess()
            self._worker.setProcessChannelMode(qt.QProcess.MergedChannels)
            self._worker.connect('readyReadStandardOutput()', self._readWorker)
            self._worker.connect('finished(int,QProcess::ExitStatus)', self._finishWorker)
            self._worker.connect('errorOccurred(QProcess::ProcessError)', self._workerError)
            self._worker.start(str(executable), ['-u',
                str(Path(__file__).with_name('surface_pair.py')), str(original_path), str(destination), str(self.logic.maxDeviationMm), self.logic.optimizationMode])
        except Exception as exc:
            self._pairJob = False
            self._extractionControls(False)
            if self._job is not None:
                self._job.cleanup()
                self._job = None
            slicer.util.errorDisplay(str(exc))

    def onEdit(self):
        if self.logic.segmentationNode is None:
            slicer.util.errorDisplay("Extraiga primero el contorno.")
            return
        if self.logic.previewNode is not None:
            self.logic.previewNode.GetDisplayNode().SetVisibility(False)
        self.logic.segmentationNode.GetDisplayNode().SetVisibility3D(True)
        slicer.util.selectModule("SegmentEditor")
        editor = slicer.modules.segmenteditor.widgetRepresentation().self().editor
        editor.setSegmentationNode(self.logic.segmentationNode)
        editor.setSourceVolumeNode(self.logic.volumeNode)
        editor.setCurrentSegmentID(self.logic.segmentId)
        self.acknowledge.checked = False

    def onCheck(self):
        if self._worker is not None:
            return
        try:
            key = self.logic.surfaceKey()
            if key == self.logic._preparedKey:
                result = self.logic.inspect()
                self.logic.showPreview()
                self._reviewedKey = key
                self.acknowledge.checked = False
                self.report.plainText = self._summaryText(result)
                return
            executable = Path(slicer.app.applicationDirPath())/'PythonSlicer.exe'
            if not executable.exists():
                executable = executable.with_suffix('')
            if not executable.exists():
                raise FileNotFoundError("No se encuentra PythonSlicer.")
            self._job = tempfile.TemporaryDirectory(prefix='dermadose_review_')
            folder = Path(self._job.name)
            writer = vtk.vtkXMLPolyDataWriter()
            writer.SetCompressorTypeToNone()
            writer.EncodeAppendedDataOff()
            writer.SetFileName(str(folder/'original_surface.vtp'))
            writer.SetInputData(self.logic._surface())
            if not writer.Write() or writer.GetErrorCode():
                raise OSError("No se pudo preparar el original para revisión.")
            job = dict(mode='review', target_triangles=self.logic.targetTriangles,
                       max_deviation_mm=self.logic.maxDeviationMm, optimization_mode=self.logic.optimizationMode,
                       smoothing_factor=0.0)
            (folder/'job.json').write_text(json.dumps(job),encoding='utf-8')
            self._reviewSourceKey = key
            self._jobVolume = self.logic.volumeNode
            self._jobVolumeMTime = self._jobVolume.GetMTime()
            self._jobImageMTime = self._jobVolume.GetImageData().GetMTime()
            self._reviewJob = True
            self._cancelled = False
            self._workerLog = ''
            self._reviewedKey = None
            self.acknowledge.checked = False
            self._extractionControls(True)
            self._worker = qt.QProcess()
            self._worker.setProcessChannelMode(qt.QProcess.MergedChannels)
            self._worker.connect('readyReadStandardOutput()', self._readWorker)
            self._worker.connect('finished(int,QProcess::ExitStatus)', self._finishWorker)
            self._worker.connect('errorOccurred(QProcess::ProcessError)', self._workerError)
            self._worker.start(str(executable), ['-u', str(Path(__file__).with_name('surface_worker.py')), str(folder)])
        except Exception as exc:
            self._reviewJob = False
            self._extractionControls(False)
            if self._job is not None:
                self._job.cleanup()
                self._job = None
            slicer.util.errorDisplay(str(exc))

    def onExport(self):
        if not self.acknowledge.checked:
            slicer.util.errorDisplay("Revise la malla y marque la casilla antes de exportar.")
            return
        target = qt.QFileDialog.getSaveFileName(
            slicer.util.mainWindow(), "Exportar superficie", "DermaDose_surface.stl", "STL (*.stl)"
        )
        if not target:
            return
        try:
            if self._reviewedKey != self.logic.surfaceKey():
                self.acknowledge.checked = False
                raise ValueError("La malla cambió desde la revisión. Pulse Revisar malla y compruebe la nueva vista previa.")
            with self.busy():
                registration = None
                if self.exportAnchor.checked:
                    node = self.anchorList.currentNode()
                    if not self.aligned.checked:
                        raise ValueError("Confirme la orientación alineada para utilizar este registro con un punto.")
                    if node is None or node.GetNumberOfControlPoints() != 1 or node.GetNthControlPointPositionStatus(0) != node.PositionDefined:
                        raise ValueError("Seleccione una lista Markups con un solo punto definido en el TC de la malla.")
                    if node.GetParentTransformNode() or self.logic.volumeNode.GetParentTransformNode():
                        raise ValueError("Use el volumen y la marca en el marco original del TC, sin transformaciones de escena.")
                    origin = node.GetNodeReferenceID("DermaDoseAnchorVolume")
                    if origin and origin != self.logic.volumeNode.GetID():
                        raise ValueError("La marca seleccionada pertenece a otro TC.")
                    ras = self.anchorRAS(node)
                    registration = make_anchor_registration(ras, [field.text for field in self.tableInputs])
                self.logic.export(Path(target), registration=registration)
            message = f"Exportados {target} y su archivo .json"
            if registration is not None:
                message += f"\nRegistro: {Path(target).parent / 'registro_tc.json'}"
            slicer.util.infoDisplay(message)
        except Exception as exc:
            slicer.util.errorDisplay(str(exc))


def make_anchor_registration(ras, fields):
    try:
        lateral, height, distance = [float(str(value).strip().replace(",", ".")) for value in fields]
    except ValueError as exc:
        raise ValueError("Introduzca las tres medidas del tablero en mm, incluido el cero si corresponde.") from exc
    if not np.isfinite([*ras, lateral, height, distance]).all() or min(height, distance) < 0:
        raise ValueError("Compruebe las medidas: la altura y la distancia deben ser positivas o cero.")
    if distance < 150:
        raise ValueError(f"Distancia cabecera–hombros de {distance:g} mm: con la cabeza sobre la mesa se esperan "
                         "al menos 150 mm (típico, 300–450 mm). Las medidas van en mm: 40 cm son 400 mm.")
    return {"anchor_ct_lps_mm": [-ras[0], -ras[1], ras[2]],
            "anchor_table_mm": [lateral, -height, -distance],
            "rotation_table_from_ct": np.eye(3).tolist(),
            "anchor_definition": "posterior_shoulder_midline",
            "orientation_basis": "operator_confirmed_aligned_head_first_supine"}


class DermaDoseSurfaceLogic(ScriptedLoadableModuleLogic):
    def __init__(self):
        super().__init__()
        self.segmentationNode = None
        self.volumeNode = None
        self.segmentId = None
        self.thresholdHU = None
        self.smoothingFactor = DEFAULT_SMOOTHING_FACTOR
        self.appliedSmoothing = 0.0
        self._unsmoothedPrepared = None
        self._unsmoothedDecimation = None
        self._unsmoothedKey = None
        self.targetTriangles = 150000
        self.maxDeviationMm = 1.0
        self.optimizationMode = "fast"
        self.rdsrPose = None
        self._qaKey = None
        self._qaResult = None
        self.previewNode = None
        self._preparedKey = None
        self._preparedPoly = None
        self.decimation = None


    def installExtraction(self, folder, volume, threshold_hu):
        """Import finished output on the main thread without re-decimation."""
        reader = vtk.vtkXMLPolyDataReader()
        reader.SetFileName(str(folder/'surface.vtp'))
        reader.Update()
        poly = vtk.vtkPolyData()
        poly.DeepCopy(reader.GetOutput())
        if poly.GetNumberOfPolys() < 4:
            raise ValueError('El proceso no devolvió una superficie válida.')
        body = np.load(folder/'body.npy')
        if tuple(body.shape) != tuple(slicer.util.arrayFromVolume(volume).shape):
            raise ValueError('La geometría del resultado no coincide con el TC.')
        previous = self.segmentationNode
        seg = slicer.mrmlScene.AddNewNodeByClass('vtkMRMLSegmentationNode', 'DermaDose external contour')
        try:
            seg.CreateDefaultDisplayNodes()
            seg.SetReferenceImageGeometryParameterFromVolumeNode(volume)
            # The segmentation keeps the voxel contour; smoothing is applied to the reduced mesh.
            seg.GetSegmentation().SetConversionParameter("Smoothing factor", "0")
            segment_id = seg.GetSegmentation().AddEmptySegment('ExternalContour', 'External contour')
            slicer.util.updateSegmentBinaryLabelmapFromArray(body, seg, segment_id, volume)
            segment = seg.GetSegmentation().GetSegment(segment_id)
            original_reader = vtk.vtkXMLPolyDataReader()
            original_reader.SetFileName(str(folder/'original_surface.vtp'))
            original_reader.Update()
            original = vtk.vtkPolyData()
            original.DeepCopy(original_reader.GetOutput())
            segment.AddRepresentation('Closed surface', original)
            seg.GetDisplayNode().SetVisibility3D(False)
            self.segmentationNode, self.volumeNode = seg, volume
            self.segmentId, self.thresholdHU = segment_id, float(threshold_hu)
            self.decimation = json.loads((folder/'result.json').read_text(encoding='utf-8'))
            self._preparedPoly = poly
            self._preparedKey = (seg.GetID(), original.GetMTime(), original.GetPoints().GetMTime(),
                                 original.GetPolys().GetMTime(), self.targetTriangles, self.maxDeviationMm, self.optimizationMode)
            self._rememberUnsmoothed()
            if previous is not None and previous.GetScene() is not None:
                previous.GetDisplayNode().SetVisibility(False)
            slicer.util.resetThreeDViews()
            return seg
        except Exception:
            slicer.mrmlScene.RemoveNode(seg)
            raise

    def extract(self, volume, threshold_hu):
        if volume is None or volume.GetImageData() is None:
            raise ValueError("Cargue y seleccione una serie de TC.")
        if volume.GetParentTransformNode():
            raise ValueError("Endurezca la transformación del TC antes de extraer la malla.")
        values = slicer.util.arrayFromVolume(volume)
        if values.ndim != 3:
            raise ValueError("El volumen seleccionado debe ser escalar y tridimensional.")
        mask = values >= threshold_hu
        if not np.any(mask):
            raise ValueError("El umbral no selecciona ningún vóxel.")
        # Keep only the largest 3D connected body. Table contact still needs manual review.
        labels, _ = ndimage.label(mask, structure=ndimage.generate_binary_structure(3, 1))
        sizes = np.bincount(labels.ravel())
        sizes[0] = 0
        body = labels == int(np.argmax(sizes))
        del labels, mask
        body = ndimage.binary_fill_holes(body).astype(np.uint8)
        previous = self.segmentationNode
        seg = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentationNode", "DermaDose external contour")
        try:
            seg.CreateDefaultDisplayNodes()
            seg.SetReferenceImageGeometryParameterFromVolumeNode(volume)
            # The segmentation keeps the voxel contour; smoothing is applied to the reduced mesh.
            seg.GetSegmentation().SetConversionParameter("Smoothing factor", "0")
            segment_id = seg.GetSegmentation().AddEmptySegment("ExternalContour", "External contour")
            slicer.util.updateSegmentBinaryLabelmapFromArray(body, seg, segment_id, volume)
            if not seg.CreateClosedSurfaceRepresentation():
                raise RuntimeError("No se pudo generar la superficie cerrada.")
            seg.GetDisplayNode().SetAllSegmentsVisibility(True)
            if previous is not None and previous.GetScene() is not None:
                previous.GetDisplayNode().SetVisibility(False)
            self._preparedKey = None
            self._preparedPoly = None
            if self.previewNode is not None and self.previewNode.GetScene() is not None:
                self.previewNode.GetDisplayNode().SetVisibility(False)
            self.segmentationNode, self.volumeNode = seg, volume
            self.segmentId, self.thresholdHU = segment_id, float(threshold_hu)
            self.appliedSmoothing, self._unsmoothedPrepared, self._unsmoothedKey = 0.0, None, None
            slicer.util.resetThreeDViews()
            return seg
        except Exception:
            slicer.mrmlScene.RemoveNode(seg)
            raise

    def _surface(self):
        if (not self.segmentationNode or not self.segmentId or not self.volumeNode
                or self.segmentationNode.GetScene() is None or self.volumeNode.GetScene() is None):
            raise ValueError("Extraiga primero la superficie del TC.")
        if self.volumeNode.GetParentTransformNode() or self.segmentationNode.GetParentTransformNode():
            raise ValueError("Endurezca las transformaciones antes de exportar.")
        self.segmentationNode.CreateClosedSurfaceRepresentation()
        segment = self.segmentationNode.GetSegmentation().GetSegment(self.segmentId)
        if segment is None:
            raise ValueError("El segmento ya no existe; vuelva a extraer la superficie.")
        poly = segment.GetRepresentation("Closed surface")
        if poly is None or poly.GetNumberOfPolys() == 0:
            raise ValueError("No se pudo obtener la superficie del segmento.")
        return poly

    def _rememberUnsmoothed(self):
        """The reduced, validated mesh before smoothing; smoothing always starts from it."""
        self._unsmoothedPrepared = self._preparedPoly
        self._unsmoothedDecimation = dict(self.decimation or {})
        self._unsmoothedDecimation.pop("surface_smoothing", None)
        self._unsmoothedKey = self._preparedKey
        self.appliedSmoothing = 0.0

    def unsmoothedPrepared(self):
        if self._unsmoothedPrepared is None or self._unsmoothedKey != self.surfaceKey():
            raise ValueError("Pulse primero Revisar malla para preparar la malla reducida; el suavizado se aplica sobre ella.")
        return self._unsmoothedPrepared

    def installSmoothed(self, folder):
        """Use the smoothed reduced mesh; the segmentation keeps the voxel contour."""
        reader = vtk.vtkXMLPolyDataReader()
        reader.SetFileName(str(Path(folder)/"surface.vtp"))
        reader.Update()
        poly = vtk.vtkPolyData()
        poly.DeepCopy(reader.GetOutput())
        if poly.GetNumberOfPolys() < 4:
            raise ValueError("El suavizado no devolvió una superficie válida.")
        self.decimation = json.loads((Path(folder)/'result.json').read_text(encoding='utf-8'))
        self.appliedSmoothing = float(self.decimation["surface_smoothing"]["factor"])
        self._preparedPoly = poly

    def surfaceKey(self):
        representation = self._surface()
        return (self.segmentationNode.GetID(), representation.GetMTime(),
                representation.GetPoints().GetMTime(), representation.GetPolys().GetMTime(),
                self.targetTriangles, self.maxDeviationMm, self.optimizationMode)

    def preparedSurface(self):
        key = self.surfaceKey()
        if key != self._preparedKey:
            self._preparedPoly, self.decimation = simplify_surface(
                self._surface(), self.targetTriangles, max_deviation_mm=self.maxDeviationMm,
                optimization_mode=self.optimizationMode, fallback_step_triangles=100000)
            self._preparedKey = key
            self._rememberUnsmoothed()
        return self._preparedPoly

    def showPreview(self):
        poly = self.preparedSurface()
        if self.previewNode is None or self.previewNode.GetScene() is None:
            self.previewNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLModelNode", "DermaDose export preview")
            self.previewNode.CreateDefaultDisplayNodes()
        self.previewNode.SetAndObservePolyData(poly)
        self.previewNode.GetDisplayNode().SetColor(0.85, 0.7, 0.55)
        self.previewNode.GetDisplayNode().SetVisibility(True)
        self.segmentationNode.GetDisplayNode().SetVisibility3D(False)

    def inspect(self):
        poly = self.preparedSurface()
        qa_key = (self._preparedKey, self.appliedSmoothing, self.segmentationNode.GetMTime(),
                  self.volumeNode.GetMTime(), self.volumeNode.GetImageData().GetMTime())
        if qa_key == self._qaKey:
            from copy import deepcopy
            return deepcopy(self._qaResult)
        quality = self.decimation.get("surface_quality")
        if quality is None or self.appliedSmoothing > 0:
            quality = surface_quality(poly)
        mask = slicer.util.arrayFromSegmentBinaryLabelmap(
            self.segmentationNode, self.segmentId, self.volumeNode
        )
        # Axis order is KJI. A contour touching any image face may be truncated.
        touches = [name for name, face in zip(
            ("K mínimo", "K máximo", "J mínimo", "J máximo", "I mínimo", "I máximo"),
            (mask[0], mask[-1], mask[:, 0], mask[:, -1], mask[:, :, 0], mask[:, :, -1]),
        ) if np.any(face)]
        warnings = ["La mesa puede quedar conectada al paciente; revise cortes y vista 3D."]
        if touches:
            warnings.append("El contorno alcanza el límite del TC: " + ", ".join(touches))
        if quality["components"] != 1:
            warnings.append("Hay varios componentes de superficie; revise objetos extraños.")
        if quality["boundary_edges"]:
            warnings.append("Hay aristas abiertas; revise la integridad de la malla.")
        if self.decimation.get("fallback_original"):
            warnings.append("No se obtuvo una reducción que cumpla el margen y las tolerancias. Se conserva el original para revisión; la exportación reducida no está disponible.")
        if not self.decimation["target_reached"]:
            warnings.append("Margen no alcanzado sin alterar la superficie. Revise el diagnóstico de simplificación.")
        if self.decimation.get("below_range_without_subdivision"):
            warnings.append("El original tiene menos de 100 000 caras; se conserva sin añadir triángulos artificiales.")
        warnings.append("El número de caras no certifica la precisión de la PSD; compare 150 000 y 300 000.")
        smoothing = self.decimation.get("surface_smoothing") or {}
        if smoothing.get("warning"):
            warnings.append(smoothing["warning"])
        result = {
            **quality,
            "original_triangles": self.decimation["input_triangles"],
            "warnings": warnings,
        }
        self._qaKey, self._qaResult = qa_key, result
        from copy import deepcopy
        return deepcopy(result)

    def export(self, path, registration=None):
        path = Path(path)
        if path.suffix.lower() != ".stl":
            raise ValueError("Seleccione un nombre terminado en .stl.")
        json_path = path.with_suffix(".json")
        registration_path = path.parent / "registro_tc.json"
        if registration is not None and (registration_path.exists() or registration_path == json_path):
            raise FileExistsError("El registro necesita un registro_tc.json libre y un nombre distinto para la malla.")
        if path.exists() or json_path.exists():
            raise FileExistsError("Ya existe el STL o su JSON; elija un nombre nuevo (por ejemplo superficie_150k_v3.stl).")
        qa = self.inspect()
        poly = self.preparedSurface()
        if not self.decimation.get("export_allowed", False):
            raise ValueError("No hay una reducción válida dentro de 100 000–200 000 caras. "
                             "Se conserva el original; no se cerrarán agujeros ni se forzará su geometría.")
        from patient_position import read_ct_volume
        ct_pose = read_ct_volume(self.volumeNode)
        matrix = vtk.vtkMatrix4x4()
        self.volumeNode.GetIJKToRASMatrix(matrix)
        affine = [[matrix.GetElement(i, j) for j in range(4)] for i in range(4)]
        anchors, anchor_method = estimate_chest_anchor(slicer.util.arrayFromVolume(self.volumeNode), affine)
        # Stage in the destination filesystem. Never overwrite an existing file.
        with tempfile.TemporaryDirectory(prefix="dermadose_", dir=str(path.parent)) as folder:
            staged = Path(folder) / "surface.stl"
            disk_quality = write_stl_checked(poly, staged)
            metadata = {
                "schema_version": 5, "module_version": MODULE_VERSION,
                "patient_position_evidence": {"ct": ct_pose, "rdsr": self.rdsrPose,
                    "registration_established": False, "transform_applied": False},
                "anatomical_anchors_ras_mm": anchors,
                "anatomical_anchor_method": anchor_method,
                "decimation": self.decimation,
                "surface_definition": "external CT contour, not histological skin",
                "mesh_file": path.name,
                "mesh_sha256": hashlib.sha256(staged.read_bytes()).hexdigest(),
                "coordinate_system": "RAS", "length_unit": "mm",
                "ijk_to_ras_mm": [[matrix.GetElement(i, j) for j in range(4)] for i in range(4)],
                "threshold_minimum_hu": self.thresholdHU,
                "processing": ["threshold", "largest_6_connected_component", "fill_enclosed_holes"]
                              + ([self.decimation["surface_extraction"]] if (self.decimation or {}).get("surface_extraction")
                                 else ["binary_mask_contour"])
                              + ["checked_decimation"]
                              + (["windowed_sinc_smoothing"] if self.appliedSmoothing > 0 else [])
                              + ["STL_readback_validation"],
                "surface_smoothing": (self.decimation or {}).get("surface_smoothing",
                                                                 {"factor": self.appliedSmoothing,
                                                                  "applied": self.appliedSmoothing > 0}),
                "manual_edits": "Manual changes are not automatically recorded",
                "quality": qa, "stl_quality": disk_quality,
                "rdsr_registration": "Not established; verify geometry separately before dose calculation",
            }
            created_stl = created_json = created_registration = False
            try:
                with path.open("xb") as output:
                    created_stl = True
                    with staged.open("rb") as source:
                        import shutil
                        shutil.copyfileobj(source, output)
                with json_path.open("x", encoding="utf-8") as output:
                    created_json = True
                    json.dump(metadata, output, indent=2, ensure_ascii=False)
                    output.write("\n")
                if registration is not None:
                    with registration_path.open("x", encoding="utf-8") as output:
                        created_registration = True
                        json.dump({**registration, "mesh_sha256": metadata["mesh_sha256"]}, output, indent=2)
            except Exception:
                if created_registration:
                    registration_path.unlink(missing_ok=True)
                if created_stl:
                    path.unlink(missing_ok=True)
                if created_json:
                    json_path.unlink(missing_ok=True)
                raise
        return metadata


class DermaDoseSurfaceTest(ScriptedLoadableModuleTest):
    def runTest(self):
        self.setUp()
        self.testSyntheticContour()
        self.testDecimation()
        self.testSmoothing()

    def testSyntheticContour(self):
        data = np.full((32, 32, 32), -1000, dtype=np.int16)
        data[5:27, 6:26, 7:25] = 50
        data[11:14, 12:15, 13:16] = -1000  # enclosed cavity must be filled
        data[1:3, 1:3, 1:3] = 50  # disconnected object must be discarded
        volume = slicer.util.addVolumeFromArray(data, name="DermaDose synthetic CT")
        logic = DermaDoseSurfaceLogic()
        try:
            logic.extract(volume, -350)
            qa = logic.inspect()
            self.assertGreater(qa["triangles"], 0)
            self.assertEqual(qa["components"], 1)
            self.assertEqual(qa["boundary_edges"], 0)
            with tempfile.TemporaryDirectory() as folder:
                output = Path(folder) / "surface.stl"
                metadata = logic.export(output)
                self.assertTrue(output.exists())
                self.assertEqual(metadata["mesh_sha256"], hashlib.sha256(output.read_bytes()).hexdigest())
                self.assertEqual(metadata["coordinate_system"], "RAS")
                self.assertEqual(json.loads(output.with_suffix(".json").read_text())["length_unit"], "mm")
                with self.assertRaises(FileExistsError):
                    logic.export(output)
        finally:
            if logic.segmentationNode:
                slicer.mrmlScene.RemoveNode(logic.segmentationNode)
            slicer.mrmlScene.RemoveNode(volume)


    def testDecimation(self):
        sphere = vtk.vtkSphereSource()
        sphere.SetThetaResolution(400)
        sphere.SetPhiResolution(300)
        sphere.Update()
        reduced, info = simplify_surface(sphere.GetOutput(), 150000)
        self.assertGreater(info["input_triangles"], 150000)
        self.assertLessEqual(info["output_triangles"], 150000)
        quality = surface_quality(reduced)
        self.assertEqual(quality["components"], 1)
        self.assertEqual(quality["boundary_edges"], 0)
        self.assertEqual(quality["nonmanifold_edges"], 0)
        small = vtk.vtkSphereSource()
        small.Update()
        _, unchanged = simplify_surface(small.GetOutput(), 150000)
        self.assertEqual(unchanged["input_triangles"], unchanged["output_triangles"])
        plane = vtk.vtkPlaneSource()
        plane.Update()
        with self.assertRaises(ValueError):
            simplify_surface(plane.GetOutput(), 150000)

    def testSmoothing(self):
        from surface_worker import make_surface
        from surface_processing import smooth_surface
        grid = np.indices((60, 60, 60)) - 29.5
        body = (np.sqrt((grid**2).sum(axis=0)) <= 22).astype(np.uint8)
        raw = make_surface(body, np.eye(4).tolist())
        smooth, info = smooth_surface(raw, 0.5)
        self.assertTrue(info["applied"])
        self.assertEqual(smooth.GetNumberOfPolys(), raw.GetNumberOfPolys())
        quality = surface_quality(smooth)
        self.assertEqual(quality["boundary_edges"], 0)
        self.assertEqual(quality["components"], 1)
        self.assertLess(info["max_deviation_from_unsmoothed_mm"], 1.0)
        self.assertLess(abs(info["relative_volume_change"]), 0.02)
        unchanged, info0 = smooth_surface(raw, 0.0)
        self.assertFalse(info0["applied"])
        self.assertEqual(unchanged.GetNumberOfPoints(), raw.GetNumberOfPoints())
