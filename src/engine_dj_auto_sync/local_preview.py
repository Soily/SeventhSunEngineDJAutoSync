"""Read-only local playlist planning for the GUI and native probes."""
from pathlib import Path
import posixpath


def local_hierarchy(cfg, database):
    from .core.hierarchy import Hierarchy
    from .core.library_compare import read_engine, read_inventory
    from .core.path_mapper import PosixPathMapper
    from .engine_import import check_target

    if cfg.path_mappings or not all(posixpath.isabs(p) for p in cfg.music_folders):
        raise ValueError('Use absolute local music folders without Windows aliases.')
    if not cfg.engine_databases:
        raise ValueError('Select an Engine DJ database.')
    mapper = PosixPathMapper()
    snapshots = [read_engine(Path(path).absolute(), mapper, cfg.target_playlist,
                             cfg.target_playlist_id if i == 0 else -1)
                 for i, path in enumerate(cfg.engine_databases)]
    check_target(cfg, snapshots[0])
    from .core.playlist_names import read_bindings
    return Hierarchy(cfg, mapper, read_inventory(database), snapshots,
                     read_bindings(database, snapshots[0].uuid, snapshots[0].playlist_ids[0]))
