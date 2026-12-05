"""The desktop serves the same built renderer in development and packaged apps."""

from wecanfindintern.desktop.runtime import DesktopPaths


def test_development_uses_frontend_dist_even_before_build(tmp_path):
    (tmp_path / "frontend").mkdir()
    paths = DesktopPaths(tmp_path / "user", tmp_path)
    assert paths.web == tmp_path / "frontend" / "dist"


def test_packaged_app_uses_forge_resource_basename(tmp_path):
    paths = DesktopPaths(tmp_path / "user", tmp_path / "resources")
    assert paths.web == tmp_path / "resources" / "dist"
