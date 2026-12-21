from types import SimpleNamespace

import pytest
from azure.core.exceptions import ResourceExistsError, ResourceNotFoundError


class MemoryContainer:
    def __init__(self, name):
        self.container_name = name
        self.blobs = {}

    def upload_blob(self, name, data, *, overwrite, content_settings):
        assert overwrite is False
        if name in self.blobs:
            raise ResourceExistsError()
        self.blobs[name] = data

    def download_blob(self, name):
        if name not in self.blobs:
            error = ResourceNotFoundError()
            error.error_code = "BlobNotFound"
            raise error
        return SimpleNamespace(readall=lambda: self.blobs[name])


@pytest.fixture
def containers():
    return MemoryContainer("landing"), MemoryContainer("bronze")
