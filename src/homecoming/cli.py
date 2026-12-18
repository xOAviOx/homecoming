"""The command line. Each pipeline stage is one command, and `run` chains them."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import typer

from homecoming import collect as collect_stage
from homecoming import db, draft, grouping, normalize, rank, report, resolve, site, verify
from homecoming.config import ConfigError, Settings
from homecoming.context import Context

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Find bug fixes that Linux distros carry but never sent upstream.",
)

Projects = Annotated[
    list[str] | None,
    typer.Option("--project", "-p", help="Only this project (a name from projects.toml)."),
]


@contextmanager
def _open(projects: list[str] | None) -> Iterator[Context]:
    try:
        ctx = Context.open(Settings.from_env(), projects or ())
    except (ConfigError, db.SchemaMismatch) as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    try:
        yield ctx
    finally:
        ctx.close()


def _stage(ctx: Context, name: str, stage: Callable[..., dict[str, int]], **options) -> None:
    started = db.utcnow()
    stats = stage(ctx, **options)
    db.record_run(ctx.conn, name, started, stats)
    detail = ", ".join(f"{key}={value}" for key, value in sorted(stats.items()))
    typer.secho(f"{name}: {detail or 'nothing to do'}", bold=True)


@app.command("resolve")
def resolve_command(
    project: Projects = None,
    refresh: Annotated[bool, typer.Option(help="Ignore the week-long Repology cache.")] = False,
) -> None:
    """Stage 1: look up each project's package name in every distro."""
    with _open(project) as ctx:
        _stage(ctx, "resolve", resolve.run, refresh=refresh)


@app.command("collect")
def collect_command(
    project: Projects = None,
    distro: Annotated[list[str] | None, typer.Option(help="Only this distro.")] = None,
    force: Annotated[bool, typer.Option(help="Fetch packages that have not changed too.")] = False,
) -> None:
    """Stage 2: fetch the patches each distro carries."""
    with _open(project) as ctx:
        _stage(ctx, "collect", collect_stage.run, distros=distro or (), force=force)


@app.command("normalize")
def normalize_command() -> None:
    """Stage 3: parse patches into metadata and fingerprints."""
    with _open(None) as ctx:
        _stage(ctx, "normalize", normalize.run)


@app.command("group")
def group_command(project: Projects = None) -> None:
    """Stage 4: group patches that make the same change."""
    with _open(project) as ctx:
        _stage(ctx, "group", grouping.run)


@app.command("verify")
def verify_command(project: Projects = None) -> None:
    """Stage 5: test every patch against upstream's latest code."""
    with _open(project) as ctx:
        _stage(ctx, "verify", verify.run)


@app.command("rank")
def rank_command(project: Projects = None) -> None:
    """Stage 6: score each group."""
    with _open(project) as ctx:
        _stage(ctx, "rank", rank.run)


@app.command("publish")
def publish_command(
    out: Annotated[Path, typer.Option(help="Directory to write the site into.")] = Path("site"),
) -> None:
    """Stage 7: write the static site and data.json."""
    with _open(None) as ctx:
        _stage(ctx, "publish", site.run, out=out)
    typer.echo(f"Open {out / 'index.html'}")


@app.command("run")
def run_command(project: Projects = None) -> None:
    """Run stages 1 to 6 in order. Safe to rerun: unchanged packages are skipped."""
    with _open(project) as ctx:
        _stage(ctx, "resolve", resolve.run)
        _stage(ctx, "collect", collect_stage.run)
        _stage(ctx, "normalize", normalize.run)
        _stage(ctx, "group", grouping.run)
        _stage(ctx, "verify", verify.run)
        _stage(ctx, "rank", rank.run)
    typer.echo("Next: `homecoming top` for the list, `homecoming publish` for the site.")


@app.command("top")
def top_command(
    project: Projects = None,
    limit: Annotated[int, typer.Option("--limit", "-n", help="How many rows.")] = 25,
    min_families: Annotated[
        int, typer.Option(help="Only changes made by at least this many unrelated distros.")
    ] = 1,
    everything: Annotated[
        bool, typer.Option("--all", help="Include changes that are upstream or distro-specific.")
    ] = False,
) -> None:
    """Show the ranked list of changes that upstream is missing."""
    with _open(project) as ctx:
        groups = [
            group
            for group in report.load_groups(ctx.conn, ctx.only)
            if group["n_families"] >= min_families
            and (everything or group["view"] == report.VIEW_CANDIDATE)
        ]
    if not groups:
        typer.echo("Nothing to show. Run `homecoming run` first, or loosen the filters.")
        return
    typer.echo(f"{'score':>5}  {'project':<14} {'key':<12}  {'upstream':<16}  change")
    for group in groups[:limit]:
        distros = ", ".join(group["distros"])
        typer.echo(
            f"{group['score']:>5}  {group['project']:<14.14} {group['key']:<12}  "
            f"{report.STATUS_LABELS[group['status']]:<16}  {group['title'][:70]}  [{distros}]"
        )
    typer.echo(f"{min(limit, len(groups))} of {len(groups)} shown.")


@app.command("show")
def show_command(project: str, key: str) -> None:
    """Show one group: who carries it, and why it got its score."""
    with _open([project]) as ctx:
        groups = [g for g in report.load_groups(ctx.conn, {project}) if g["key"].startswith(key)]
    if len(groups) != 1:
        typer.secho(f"{len(groups)} groups match {key!r} in {project}.", err=True)
        raise typer.Exit(1)
    group = groups[0]
    typer.secho(group["title"], bold=True)
    typer.echo(f"project   {group['project']}  ({group['upstream_repo']})")
    typer.echo(
        f"upstream  {report.STATUS_LABELS[group['status']]}"
        f" at {group['upstream_head'][:12] or 'unknown'}"
    )
    typer.echo(f"kind      {report.INTENT_LABELS[group['intent']]}")
    typer.echo(f"score     {group['score']}")
    for reason in group["reasons"]:
        typer.echo(f"          - {reason}")
    for member in group["members"]:
        typer.echo(
            f"{member['distro_label']:<8}  {member['package']} {member['version']}  "
            f"{member['filename']}  [{report.STATUS_LABELS[member['status']]}]"
        )
        typer.echo(f"          {member['source_url']}")


@app.command("stats")
def stats_command() -> None:
    """Show what the database holds."""
    with _open(None) as ctx:
        conn = ctx.conn
        summary = report.summary(conn, report.load_groups(conn))
        per_distro = conn.execute(
            "SELECT package.distro, COUNT(DISTINCT package.id) AS packages, "
            "COUNT(patch.id) AS patches, "
            "COUNT(DISTINCT CASE WHEN package.error IS NOT NULL THEN package.id END) AS errors "
            "FROM package LEFT JOIN patch ON patch.package_id = package.id "
            "GROUP BY package.distro ORDER BY package.distro"
        ).fetchall()
        errors = conn.execute(
            "SELECT project.name AS project, package.distro, package.name, package.error "
            "FROM package JOIN project ON project.id = package.project_id "
            "WHERE package.error IS NOT NULL ORDER BY project.name, package.distro"
        ).fetchall()
    for key, value in summary.items():
        typer.echo(f"{key.replace('_', ' '):<20} {value}")
    typer.echo("")
    for row in per_distro:
        typer.echo(
            f"{row['distro']:<8} {row['packages']:>4} packages  {row['patches']:>5} patches"
            f"  {row['errors']:>3} errors"
        )
    for row in errors:
        typer.echo(f"error  {row['project']} {row['distro']}/{row['name']}: {row['error']}")


@app.command("draft")
def draft_command(
    project: str,
    key: str,
    out: Annotated[Path, typer.Option(help="Directory to write the draft into.")] = Path("drafts"),
) -> None:
    """Prepare a contribution for one group. A person reviews and submits it."""
    with _open([project]) as ctx:
        try:
            target = draft.write_draft(ctx.conn, project, key, out)
        except draft.DraftError as exc:
            typer.secho(str(exc), fg=typer.colors.RED, err=True)
            raise typer.Exit(1) from exc
    typer.echo(f"Wrote {target / 'PR.md'} and {target / 'change.patch'}.")
    typer.echo("Nothing was sent anywhere. Read it, test it, then submit it yourself.")
