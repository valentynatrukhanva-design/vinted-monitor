import pytest

from vinted_monitor import pause


@pytest.fixture(autouse=True)
def no_pause_from_another_test():
    pause.reset()
    yield
    pause.reset()
