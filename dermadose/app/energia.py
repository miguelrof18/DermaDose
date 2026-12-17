"""Evitar que Windows entre en suspensión mientras hay cálculos en la cola.

Windows asocia la petición al hilo que la hace y la retira si ese hilo termina, así que la hace un
hilo propio que vive con la aplicación. Solo evita la suspensión automática por inactividad: la
pantalla se puede apagar y la sesión bloquear, y cerrar la tapa o suspender a mano sigue
suspendiendo. Fuera de Windows no hace nada.
"""

import logging
import os
from threading import Condition, Thread

LOG = logging.getLogger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


class SinSuspension:
    def __init__(self, enabled=None, call=None):
        self.enabled = os.name == "nt" if enabled is None else enabled
        self._call = call
        self._condition = Condition()
        self._wanted = False
        self._applied = False
        self._thread = None

    @property
    def activo(self):
        return self._applied

    def set(self, wanted):
        if not self.enabled:
            return
        with self._condition:
            self._wanted = bool(wanted)
            if self._thread is None and self._wanted:
                self._thread = Thread(target=self._loop, name="dermadose-sin-suspension", daemon=True)
                self._thread.start()
            self._condition.notify_all()

    def _execution_state(self, flags):
        if self._call is not None:
            return self._call(flags)
        import ctypes
        return ctypes.windll.kernel32.SetThreadExecutionState(flags)

    def _loop(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._wanted != self._applied)
                wanted = self._wanted
            flags = ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if wanted else 0)
            try:
                if not self._execution_state(flags):
                    LOG.warning("Windows no aceptó la petición de mantener el equipo despierto.")
            except Exception:  # pragma: no cover - depende del sistema
                LOG.warning("No se pudo pedir a Windows que no suspenda el equipo.", exc_info=True)
            with self._condition:
                self._applied = wanted
                self._condition.notify_all()

    def wait_applied(self, wanted, timeout=2.):
        """Para los tests: esperar a que el hilo aplique el estado."""
        with self._condition:
            return self._condition.wait_for(lambda: self._applied == wanted, timeout)
