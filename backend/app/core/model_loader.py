import importlib
import pkgutil
from pathlib import Path


def auto_import_models(package_name: str):
    """
    Dynamically import all `models.py` modules inside a package.
    Example: auto_import_models("api.v1")
    """
    package = importlib.import_module(package_name)
    package_path = Path(package.__file__).parent
    print(f"Auto-importing models from package: {package_name} {package_path}")
    for module_info in pkgutil.walk_packages(
        [str(package_path)], prefix=f"{package_name}."
    ):
        if module_info.name.endswith(".models"):
            importlib.import_module(module_info.name)
