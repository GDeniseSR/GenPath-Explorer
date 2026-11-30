"""Cancelling an explanation that is running."""

import threading


class ExplanationCancelledError(Exception):
    pass


class ExplanationRuns:
    """The cancel signal of the latest explanation of each dataset."""

    def __init__(self):
        self._signals: dict[int, threading.Event] = {}
        self._lock = threading.Lock()

    def start(self, dataset_id: int) -> threading.Event:
        """The signal of a new run. A previous run of the same dataset is cancelled."""

        with self._lock:
            self._cancel(dataset_id)
            self._signals[dataset_id] = threading.Event()
            return self._signals[dataset_id]

    def cancel(self, dataset_id: int):
        with self._lock:
            self._cancel(dataset_id)

    def _cancel(self, dataset_id: int):
        if dataset_id in self._signals:
            self._signals[dataset_id].set()
