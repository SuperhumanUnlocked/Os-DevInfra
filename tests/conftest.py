import pytest

from tests.product_reference import configure, reference


def pytest_addoption(parser):
    group = parser.getgroup("product-reference")
    group.addoption("--gepetto-product-oracle",action="store_true",default=False)
    group.addoption("--product-root", default=r"D:\Gepetto_Os")
    group.addoption("--product-python", default=r"D:\Gepetto_Os\.venv\Scripts\python.exe")


def pytest_configure(config):
    configure(config.getoption("--product-root"), config.getoption("--product-python"))
    if config.getoption('--gepetto-product-oracle'):
        if not any(arg=='--product-root' or arg.startswith('--product-root=') for arg in config.invocation_params.args):
            raise pytest.UsageError('PRODUCT_ROOT_REQUIRED: oracle invocation must name its candidate')
        if not any(arg=='--product-python' or arg.startswith('--product-python=') for arg in config.invocation_params.args):
            raise pytest.UsageError('PRODUCT_PYTHON_REQUIRED: oracle invocation must name its interpreter')
        from gepetto_devinfra import revisions
        from pathlib import Path
        from tests.product_reference import reference
        selected=revisions.selected_binding(reference().root,require_run=True)
        if Path(__file__).resolve().parents[1]!=Path(selected['export']).resolve():
            raise pytest.UsageError('ORACLE_EXPORT_MISMATCH')
        revisions.executing_identity(reference().root)


@pytest.fixture(scope="session")
def product_reference():
    product = reference()
    if not product.root.is_dir() or not product.python.is_file():
        pytest.fail("Explicit product root and interpreter must exist")
    return product



@pytest.fixture(scope='session', autouse=True)
def verified_tool_fixture(tmp_path_factory, request):
    binary_store=None
    if request.config.getoption("--gepetto-product-oracle",default=False):
        from gepetto_devinfra import revisions
        from tests.product_reference import reference
        revisions.selected_binding(reference().root,require_run=True,binary_names=None)
        binary_store=revisions.common_directory(reference().root)/"gepetto-devinfra/bin-store"
    from tests.process_support import initialize_revision_fixture
    initialize_revision_fixture(tmp_path_factory.mktemp('verified-tools'),binary_store=binary_store)
