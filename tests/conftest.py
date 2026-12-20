import sys

import pytest

if sys.platform == "win32":
    # Nur fuer lokale Tests unter Windows: die Proactor-Ereignisschleife braucht
    # interne Sockets, die pytest-socket sonst blockiert.
    import pytest_socket

    pytest_socket.disable_socket = lambda *a, **k: None
    pytest_socket.socket_allow_hosts = lambda *a, **k: None


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations):
    yield
