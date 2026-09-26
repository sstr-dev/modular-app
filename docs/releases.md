# Release and package management

## Branches and channels

| Source | Channel | Python package | Container tags |
| --- | --- | --- | --- |
| `main` | Stable | Stable version in `pyproject.toml`; publish on matching release tag | `main`, `sha-<commit>-<package-version>` |
| `develop` | Development | Next release base plus `.devN` | `dev`, `sha-<commit>-<package-version>` |
| `vX.Y.Z` on a commit from `main` | Stable release | `X.Y.Z` | `X.Y.Z`, `stable`, `sha-<commit>-<package-version>` |

`main` contains the stable line. Development work is merged into `develop`, then promoted
to `main` through a reviewed release PR. A push to `main` does not generate a development
version. Stable package publication uses a protected version tag so repeated main builds
do not attempt to upload an already-published Python version.

For example, main can be at `0.1.0` while develop declares `0.2.0`; development builds
publish `0.2.0.dev42`. `N` must be unique and increasing within that release base.
Development versions must never replace stable package versions or the `stable` image tag.
Commit tags include the stamped package version to distinguish builds of identical source
for different channels. Moving aliases are for convenience; deployments should record image digests.

## Version policy

Use one core version for the Python distribution and all six role images: API, Flask,
worker, frontend, migration and agent. Worker task sets do not create separate versions.
External modules may version independently and declare supported core versions. A larger
application using this core can also have its own product version.

`pyproject.toml` currently declares `0.1.0`; FastAPI's factory separately declares `0.1.0`.
Keep both aligned in release commits. Build metadata must agree with the version tag.
Development builds may stamp their temporary checkout with the generated `.devN` version;
that generated version is not committed back to the branch.

| Change | Version example |
| --- | --- |
| Compatible fix | `0.1.0` → `0.1.1` |
| Feature or compatibility change during 0.x development | `0.1.1` → `0.2.0`, with migration notes |
| Stable public contracts | First `1.0.0` |
| Breaking change after 1.0 | Increment major version |

Git tags use `v<version>`, while Python metadata omits `v`. Alembic revisions and the
`/api/v1` protocol are separate identifiers. Record schema, configuration, task payload,
result and routing changes in release notes, not only package version changes.

## Stable release procedure

1. Prepare a release PR from `develop` to `main`, selecting the stable version and documenting
   changes, compatibility, migrations and queue-draining requirements.
2. Complete required checks and merge. Tag the approved main commit as `vX.Y.Z` matching
   its package/API version. Protect release tags against rewriting.
3. Build wheel/sdist, frontend assets and all role images from that commit. Verify package
   contents, license inclusion and installation from the source distribution.
4. Publish versioned artifacts and record checksums, image digests, source commit and
   schema head. Update `stable` only after every required artifact is published.
5. Publish release notes, then deploy separately using the recorded digests and a reviewed
   migration procedure. Advance develop's base version for the next development cycle.

The wheel contains application code, templates and assets. Root-level Alembic configuration
and migrations currently come from the source checkout/container; wheel-only installation
is not a complete migration deployment. Ship a matching deployment bundle as needed.

An existing release version must not be silently replaced. Resume partial publication by
verifying uploaded artifacts, or issue a new fix version. Rollback uses previous image
digests only when compatible with the database; backups and schema rollback are separate.
Drain queues before incompatible task-contract or tracking-backend changes.

## Package distribution

Use one registry namespace per owner/project. Python distributions use the package name
`modular-app`; container names can use `<registry>/<owner>/<repository>-<role>`.
Stable and development packages share the name but have distinct versions. Consumers of
development builds explicitly select a prerelease version; production uses a stable
version or image digest. See [container operations](containers.md) for target builds,
service replacement and migrations.
