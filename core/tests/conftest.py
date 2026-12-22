import pytest

from core import units


@pytest.fixture(autouse=True)
def _ru_units():
    """Тесты проверяют русские подписи: язык единиц не должен зависеть от порядка тестов и локали."""
    units.set_lang("ru")
    yield
    units.set_lang("ru")
