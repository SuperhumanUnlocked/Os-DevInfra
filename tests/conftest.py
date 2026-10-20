import pytest

from tests.product_reference import configure, reference


def pytest_addoption(parser):
    group = parser.getgroup("product-reference")
    group.addoption("--product-root", default=r"D:\Gepetto_Os")
    group.addoption("--product-python", default=r"D:\Gepetto_Os\.venv\Scripts\python.exe")


def pytest_configure(config):
    configure(config.getoption("--product-root"), config.getoption("--product-python"))


@pytest.fixture(scope="session")
def product_reference():
    product = reference()
    if not product.root.is_dir() or not product.python.is_file():
        pytest.fail("Explicit product root and interpreter must exist")
    return product



@pytest.fixture(scope='session', autouse=True)
def verified_tool_fixture(tmp_path_factory):
    from tests.process_support import initialize_revision_fixture
    initialize_revision_fixture(tmp_path_factory.mktemp('verified-tools'))
