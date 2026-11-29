"""Build hook: ship only the command-line subset of src/, installed as `supplytrace`.

The application imports its own modules as `src.x`. A package named `src` must not land in
site-packages, so the wheel installs src/ as `supplytrace` and this hook (1) leaves out the
web-only modules and (2) rewrites the `src.` imports in the copied files. The repository's
files are never changed. Everything else is configured in pyproject.toml.
"""

import os
import re

from setuptools import setup
from setuptools.command.build_py import build_py

WEB_ONLY_MODULES = {
    ("supplytrace.api", "server"),
    ("supplytrace.api", "security"),
    ("supplytrace.api", "upload_limit"),
    ("supplytrace.pipeline", "bootstrap"),
    ("supplytrace.storage", "demo"),
    ("supplytrace.storage", "database"),
}

# `from src.x import y`, `from src import y`, `import src.x`
IMPORT = re.compile(r"^(\s*)(from|import) src(?=[. ])", re.MULTILINE)


def rewrite_imports(source: str) -> str:
    return IMPORT.sub(r"\1\2 supplytrace", source)


class BuildPy(build_py):
    def find_package_modules(self, package, package_dir):
        return [
            module
            for module in super().find_package_modules(package, package_dir)
            if (module[0], module[1]) not in WEB_ONLY_MODULES
        ]

    def build_module(self, module, module_file, package):
        if isinstance(package, str):
            package = package.split(".")
        outfile = self.get_module_outfile(self.build_lib, package, module)

        os.makedirs(os.path.dirname(outfile), exist_ok=True)
        with open(module_file, encoding="utf-8") as f:
            source = f.read()
        with open(outfile, "w", encoding="utf-8", newline="\n") as f:
            f.write(rewrite_imports(source))
        return outfile, 1


setup(cmdclass={"build_py": BuildPy})
