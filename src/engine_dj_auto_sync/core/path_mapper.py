import ntpath
import posixpath
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PathMapping:
    source: str
    target: str

    def __post_init__(self):
        for path in (self.source, self.target):
            if not isinstance(path, str) or not ntpath.splitdrive(path)[0] or not ntpath.isabs(path):
                raise ValueError('Path mappings require absolute Windows paths.')


class PathMapper:
    paths = ntpath

    def __init__(self, mappings=None):
        self.mappings = sorted(mappings or [], key=lambda m: len(ntpath.normpath(m.source)), reverse=True)

    @staticmethod
    def normalize(path):
        return ntpath.normpath(path)

    def map_path(self, path):
        normalized = self.normalize(path)
        key = ntpath.normcase(normalized)
        for mapping in self.mappings:
            source = self.normalize(mapping.source)
            source_key = ntpath.normcase(source)
            if key == source_key:
                return self.normalize(mapping.target)
            prefix = source_key.rstrip('\\') + '\\'
            if key.startswith(prefix):
                return self.normalize(ntpath.join(mapping.target, normalized[len(prefix):]))
        return normalized

    def resolve_engine_path(self, stored_path, library_directory):
        return self.map_path(ntpath.normpath(ntpath.join(library_directory, stored_path)))

    def comparison_key(self, path):
        return ntpath.normcase(self.map_path(path))


class PosixPathMapper:
    """Local macOS paths for read-only playlist planning."""
    mappings = ()
    paths = posixpath
    map_path = staticmethod(posixpath.normpath)
    comparison_key = map_path

    def resolve_engine_path(self, stored_path, library_directory):
        return self.map_path(posixpath.join(library_directory, stored_path))
