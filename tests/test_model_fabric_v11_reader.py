from __future__ import annotations

from dataclasses import dataclass

from janus_spi.model_fabric_v11 import GitHubRepositoryReaderV11


@dataclass
class Result:
    returncode: int
    stdout: str = ""
    stderr: str = ""


class FakeGit:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), dict(kwargs)))
        return self.outputs.pop(0)


def test_default_branch_uses_git_symref_without_rest():
    fake = FakeGit([Result(0, "ref: refs/heads/main\tHEAD\n" + "a" * 40 + "\tHEAD\n")])

    def forbidden(*args, **kwargs):
        raise AssertionError("REST must not be used when git symref succeeds")

    reader = GitHubRepositoryReaderV11(git_runner=fake, opener=forbidden)
    assert reader.default_branch("Hawkar-usls/Hrain") == "main"
    assert reader.default_branch("Hawkar-usls/Hrain") == "main"
    assert len(fake.calls) == 1
    assert fake.calls[0][0] == ["git", "ls-remote", "--symref", "https://github.com/Hawkar-usls/Hrain.git"]


def test_branch_head_uses_exact_git_ref_and_caches():
    sha = "b" * 40
    fake = FakeGit([Result(0, f"{sha}\trefs/heads/janus/activator-state\n")])

    def forbidden(*args, **kwargs):
        raise AssertionError("REST must not be used when git ref lookup succeeds")

    reader = GitHubRepositoryReaderV11(git_runner=fake, opener=forbidden)
    assert reader.branch_head("Hawkar-usls/Hawkar-usls", "janus/activator-state") == sha
    assert reader.branch_head("Hawkar-usls/Hawkar-usls", "janus/activator-state") == sha
    assert len(fake.calls) == 1
    assert fake.calls[0][0] == [
        "git",
        "ls-remote",
        "https://github.com/Hawkar-usls/Hawkar-usls.git",
        "refs/heads/janus/activator-state",
    ]


def test_git_failure_falls_back_to_rest_branch_head():
    fake = FakeGit([Result(1, "", "transport unavailable")])
    calls = []

    class Response:
        def read(self):
            return b'{"commit":{"sha":"cccccccccccccccccccccccccccccccccccccccc"}}'

    def opener(request, timeout=20.0):
        calls.append(request.full_url)
        return Response()

    reader = GitHubRepositoryReaderV11(git_runner=fake, opener=opener)
    assert reader.branch_head("Hawkar-usls/Hawkar-usls", "main") == "c" * 40
    assert calls and calls[0].endswith("/repos/Hawkar-usls/Hawkar-usls/branches/main")


def test_unsafe_repository_and_branch_are_rejected_before_git():
    fake = FakeGit([])
    reader = GitHubRepositoryReaderV11(git_runner=fake)
    try:
        reader.branch_head("Hawkar-usls/Hawkar-usls;touch-x", "main")
    except ValueError as exc:
        assert str(exc) == "GIT_REPOSITORY_NAME_INVALID"
    else:
        raise AssertionError("unsafe repository must fail")

    try:
        reader.branch_head("Hawkar-usls/Hawkar-usls", "../../evil")
    except ValueError as exc:
        assert str(exc) == "GIT_BRANCH_NAME_INVALID"
    else:
        raise AssertionError("unsafe branch must fail")

    assert fake.calls == []

def test_cinema_sha256_git_ref_remains_exact():
    sha = "a" * 64
    fake = FakeGit([Result(0, f"{sha}\trefs/heads/main\n")])
    def forbidden(*args, **kwargs):
        raise AssertionError("No REST fallback for valid exact Git OID")
    reader = GitHubRepositoryReaderV11(git_runner=fake, opener=forbidden)
    assert reader.branch_head("Hawkar-usls/Janus_Cinema") == sha

def test_sha256_rest_fallback_and_reject_invalid_oid():
    import json
    class Response:
        def __init__(self, sha): self.sha = sha
        def read(self): return json.dumps({"commit":{"sha":self.sha}}).encode()
    for oid, expected in [("b"*64, "b"*64), ("g"*64, None), ("b"*63, None)]:
        reader = GitHubRepositoryReaderV11(git_runner=FakeGit([Result(1)]), opener=lambda *a, **kw: Response(oid))
        assert reader.branch_head("Hawkar-usls/Janus_Cinema") == expected

def test_tree_reader_preserves_sha256_reference():
    from janus_spi.file_fabric import GitHubTreeReader, FileFabricError
    import pytest
    calls=[]
    class Response:
        def read(self): return b'{"tree":[],"truncated":false}'
    def opener(req, **kw):
        calls.append(req.full_url)
        return Response()
    reader=GitHubTreeReader(opener=opener)
    oid="c"*64
    assert reader.recursive_tree("Hawkar-usls/Janus_Cinema",oid)["tree"]==[]
    assert calls[-1].endswith("/git/trees/"+oid+"?recursive=1")
    for invalid in ("g"*64,"c"*63):
        with pytest.raises(FileFabricError): reader.recursive_tree("Hawkar-usls/Janus_Cinema",invalid)
