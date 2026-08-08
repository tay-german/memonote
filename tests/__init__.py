"""Isola i test dai dati veri, prima che `app` venga importato.

Senza questo, eseguire i test scrive nel log dell'utente e legge il suo Binder.
Le variabili già impostate a mano vengono rispettate.
"""

import os
import tempfile
from pathlib import Path

_TEMPORANEA = Path(tempfile.mkdtemp(prefix="memonote-test-"))

for variabile, sottocartella in (
    ("MEMONOTE_DATA_DIR", "dati"),
    ("MEMONOTE_CACHE_DIR", "cache"),
    ("MEMONOTE_LOG_DIR", "log"),
):
    os.environ.setdefault(variabile, str(_TEMPORANEA / sottocartella))
