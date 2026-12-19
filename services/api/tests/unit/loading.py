# SPDX-License-Identifier: Apache-2.0
# Copyright TESAIoT Platform contributors

"""Load single modules of the API with everything around them stood in for."""

import importlib.util
import os
import sys
import types
from unittest.mock import MagicMock

API_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'api'))


class _StandIn(types.ModuleType):
    """A module that has whatever is asked of it."""

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        value = MagicMock(name=name)
        setattr(self, name, value)
        return value


class Api:
    """One private copy of the package ``api`` under the name ``root``."""

    def __init__(self, root):
        self.root = root
        self._package(root, API_DIR)
        for sub in ('core', 'services', 'utils', 'controllers'):
            self._package(f'{root}.{sub}', os.path.join(API_DIR, sub))

    @staticmethod
    def _package(name, path):
        module = types.ModuleType(name)
        module.__path__ = [path]
        sys.modules[name] = module

    def stand_in(self, name, **has):
        module = _StandIn(f'{self.root}.{name}')
        module.__dict__.update(has)
        sys.modules[module.__name__] = module
        return module

    def load(self, name):
        full = f'{self.root}.{name}'
        spec = importlib.util.spec_from_file_location(full, os.path.join(API_DIR, *name.split('.')) + '.py')
        module = importlib.util.module_from_spec(spec)
        sys.modules[full] = module
        spec.loader.exec_module(module)
        return module


class Collection:
    def __init__(self, *documents):
        self.documents, self.inserted = list(documents), []

    def find_one(self, query, *_):
        # like MongoDB, a query for None also matches a document without the field
        return next((dict(d) for d in self.documents if all(d.get(k) == v for k, v in query.items())), None)

    def insert_one(self, document):
        self.inserted.append(document)
        return types.SimpleNamespace(inserted_id='1')

    def update_one(self, *_, **__):
        pass
