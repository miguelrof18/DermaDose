"""Standalone extraction; no Qt or MRML objects are accessed here."""
import json
from pathlib import Path
import sys
import time
import traceback
import numpy as np
from scipy import ndimage
import vtk
from vtk.util.numpy_support import numpy_to_vtk
from surface_processing import simplify_surface, smooth_surface


def largest_body(values, threshold, progress=print):
    if values.ndim != 3 or not np.isfinite(threshold):
        raise ValueError('Se requiere un TC escalar 3D y un umbral finito.')
    if values.size > 160_000_000:
        raise ValueError('TC de más de 160 millones de vóxeles. Recorte una ROI o remuestree el TC antes de extraer.')
    progress('Aplicando umbral')
    mask = values >= threshold
    if not np.any(mask):
        raise ValueError('El umbral no selecciona ningún vóxel.')
    progress('Buscando el componente corporal principal')
    labels, count = ndimage.label(mask)
    del mask
    sizes = np.zeros(count + 1, dtype=np.int64)
    flat = labels.reshape(-1)
    for start in range(0, len(flat), 1_000_000):
        sizes += np.bincount(flat[start:start+1_000_000], minlength=count + 1)
    sizes[0] = 0
    body = labels == int(np.argmax(sizes))
    del flat, labels, sizes
    progress('Rellenando cavidades internas')
    return ndimage.binary_fill_holes(body).astype(np.uint8)


PV_MARGIN_HU = 25
HU_SURFACE_MAX_TRIANGLES = 500000


def partial_volume_field(values, body, threshold):
    """HU volume whose iso-surface at threshold - 0.5 has exactly the sign pattern of ``body``.

    Contouring the binary mask places every vertex half-way between voxel centres and
    leaves one-voxel terraces on gently curved skin. Contouring the HU values instead
    interpolates the partial-volume transition at the skin, which removes the terraces.
    Voxels are clamped only where their HU disagrees with the mask (filled cavities and
    other components), so the topology is that of the mask.
    """
    field = np.clip(values, -32768, 32767).astype(np.int16)
    inside = body.astype(bool)
    level = int(np.ceil(threshold)) - 0.5
    # Keep every voxel at least PV_MARGIN_HU from the level: values just past the
    # threshold would put vertices a few micrometres from a voxel corner, and the
    # resulting slivers break the topology of the reduced mesh. Shift <= margin/gradient.
    upper, lower = int(level + 0.5) + PV_MARGIN_HU, int(level - 0.5) - PV_MARGIN_HU
    field[inside & (field < upper)] = upper
    field[~inside & (field > lower)] = lower
    return field, level


def make_surface(body, ijk_to_ras, values=None, threshold=None):
    """Closed contour in RAS: from the HU partial volume if ``values`` is given, else from the mask."""
    if values is not None:
        scalars, level = partial_volume_field(values, body, threshold)
        background = int(level - 0.5) - 1
    else:
        scalars, level, background = body, 0.5, 0
    image = vtk.vtkImageData()
    image.SetDimensions(*scalars.shape[::-1])
    flat = np.ascontiguousarray(scalars).ravel()   # kept alive until the contour is computed
    image.GetPointData().SetScalars(numpy_to_vtk(flat, deep=False))
    pad = vtk.vtkImageConstantPad()
    pad.SetInputData(image)
    nx, ny, nz = scalars.shape[::-1]
    pad.SetOutputWholeExtent(-1, nx, -1, ny, -1, nz)
    pad.SetConstant(background)
    contour = vtk.vtkFlyingEdges3D()
    contour.SetInputConnection(pad.GetOutputPort())
    contour.SetValue(0, level)
    contour.ComputeNormalsOff()
    contour.Update()
    matrix = vtk.vtkMatrix4x4()
    for i in range(4):
        for j in range(4):
            matrix.SetElement(i, j, ijk_to_ras[i][j])
    transform = vtk.vtkTransform()
    transform.SetMatrix(matrix)
    apply = vtk.vtkTransformPolyDataFilter()
    apply.SetInputConnection(contour.GetOutputPort())
    apply.SetTransform(transform)
    apply.Update()
    poly = vtk.vtkPolyData()
    poly.DeepCopy(apply.GetOutput())
    return poly


def run(folder):
    folder = Path(folder)
    job = json.loads((folder/'job.json').read_text(encoding='utf-8'))
    def progress(message):
        print(message, flush=True)
    start = time.perf_counter()
    if job.get('mode') == 'smooth':
        # Smooth the reduced, validated mesh: same faces and topology, no new reduction.
        reader = vtk.vtkXMLPolyDataReader()
        reader.SetFileName(str(folder/'raw_surface.vtp'))
        reader.Update()
        poly, smoothing = smooth_surface(reader.GetOutput(), job['smoothing_factor'], progress)
        writer = vtk.vtkXMLPolyDataWriter()
        writer.SetCompressorTypeToNone()
        writer.EncodeAppendedDataOff()
        writer.SetFileName(str(folder/'surface.vtp'))
        writer.SetInputData(poly)
        if not writer.Write() or writer.GetErrorCode():
            raise OSError('No se pudo guardar la superficie suavizada.')
        result = json.loads((folder/'decimation.json').read_text(encoding='utf-8'))
        result['surface_smoothing'] = smoothing
        (folder/'result.json').write_text(json.dumps(result), encoding='utf-8')
        progress(f"Suavizado terminado en {time.perf_counter() - start:.1f} s")
        return
    if job.get('mode') == 'review':
        reader = vtk.vtkXMLPolyDataReader()
        reader.SetFileName(str(folder/'original_surface.vtp'))
        reader.Update()
        poly = reader.GetOutput()
        smoothing = dict(method="windowed_sinc_slicer_closed_surface_rule", factor=0.0, applied=False)
        reduced = None
    else:
        values = np.load(folder/'input.npy', mmap_mode='r')
        body = largest_body(values, job['threshold_hu'], progress)
        progress('Construyendo superficie cerrada en coordenadas RAS (volumen parcial en HU)')
        poly = make_surface(body, job['ijk_to_ras'], values, job['threshold_hu'])
        del values
        extraction = 'hu_partial_volume_isosurface'
        reduced, decimation = simplify_surface(poly, job['target_triangles'], progress,
                                               max_deviation_mm=job.get('max_deviation_mm', 1.0),
                                               optimization_mode=job.get('optimization_mode', 'fast'),
                                               fallback_step_triangles=100000,
                                               maximum_budget_triangles=HU_SURFACE_MAX_TRIANGLES)
        if not decimation['export_allowed']:
            progress('La malla del volumen parcial no se reduce sin cambiar la topología; '
                     'se usa el contorno binario de la máscara')
            poly = make_surface(body, job['ijk_to_ras'])
            extraction = 'binary_mask_contour_after_hu_reduction_failed'
            reduced = None
        poly, smoothing = smooth_surface(poly, job.get('smoothing_factor', 0.0), progress)
        original_writer = vtk.vtkXMLPolyDataWriter()
        original_writer.SetCompressorTypeToNone()
        original_writer.EncodeAppendedDataOff()
        original_writer.SetFileName(str(folder/'original_surface.vtp'))
        original_writer.SetInputData(poly)
        if not original_writer.Write() or original_writer.GetErrorCode():
            raise OSError('No se pudo conservar la superficie original.')
        np.save(folder/'body.npy', body)
    if job.get('mode') == 'review' or reduced is None:
        poly, decimation = simplify_surface(poly, job['target_triangles'], progress,
                                           max_deviation_mm=job.get('max_deviation_mm', 1.0),
                                           optimization_mode=job.get('optimization_mode','fast'),
                                           fallback_step_triangles=100000)
    else:
        poly = reduced
    progress('Guardando el resultado para Slicer')
    writer = vtk.vtkXMLPolyDataWriter()
    writer.SetCompressorTypeToNone()
    writer.EncodeAppendedDataOff()
    writer.SetFileName(str(folder/'surface.vtp'))
    writer.SetInputData(poly)
    if not writer.Write() or writer.GetErrorCode():
        raise OSError('No se pudo guardar la superficie temporal.')
    decimation['surface_smoothing'] = smoothing
    if job.get('mode') != 'review':
        decimation['surface_extraction'] = extraction
    decimation['elapsed_seconds'] = time.perf_counter() - start
    (folder/'result.json').write_text(json.dumps(decimation), encoding='utf-8')
    progress(f"Extracción terminada en {decimation['elapsed_seconds']:.1f} s")


if __name__ == '__main__':
    try:
        run(sys.argv[1])
    except Exception:
        traceback.print_exc()
        sys.exit(1)

