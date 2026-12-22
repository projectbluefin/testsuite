"""Steps for chairlift_help_and_maintenance.feature: the Help links against
the image's own Control Center configuration, and Powerwash against bootc
(projectbluefin/testsuite#1326).

The Help page lists one row per link the configuration names
(help_page.help_resources_group: website, issues, chat), titled by ChairLift
(internal/views/pageview HelpResources). The first configuration file that
exists wins (CONFIG.md): /etc/chairlift/config.yml, then
/usr/share/chairlift/config.yml.
"""

import json
import re
from urllib.parse import urlparse

from behave import step

try:
    from steps import navigation_steps as nav
except ImportError:
    from tests.chairlift.features.steps import navigation_steps as nav

base = nav.base

CONFIG_FILES = ("/etc/chairlift/config.yml", "/usr/share/chairlift/config.yml")
HELP_GROUP = "Help & Resources"
# Configuration key -> row title, in ChairLift's order.
HELP_LINKS = (("website", "Browse Documentation"), ("issues", "Report a Problem"), ("chat", "Ask for Help"))
LINK_LINE = re.compile(r"^\s+(website|issues|chat):\s*(\S+)\s*(?:#.*)?$")
# ChairLift resolves the aggregate issues link against the booted image's own
# repository (pageview.ReportIssueURL in projectbluefin/chairlift): the
# configured host cannot start an issue, so the row subtitle becomes
# https://github.com/OWNER/REPO/issues/new/choose, with OWNER/REPO classified
# from the image descriptor haystack (imageinfo Variant + ReportRepo).
AGGREGATE_ISSUES_HOST = "issues.projectbluefin.io"
REPORT_REPOS = (
    ("bluefin-lts", "ublue-os/bluefin-lts"),
    ("dakota", "projectbluefin/dakota"),
    ("bluefin", "ublue-os/bluefin"),
    ("bazzite", "ublue-os/bazzite"),
)
READ_CONFIG = (
    "for f in " + " ".join(CONFIG_FILES) + '; do if [ -e "$f" ]; then echo "file=$f"; cat "$f"; exit 0; fi; done; '
    "echo file=none"
)
# ChairLift's imageinfo.DescriptorPath.
READ_IMAGE = "cat /usr/share/ublue-os/image-info.json 2>/dev/null || true"


def _is_aggregate_issues_url(url: str) -> bool:
    return (urlparse(url.strip()).hostname or "").lower() == AGGREGATE_ISSUES_HOST


def report_issue_url(configured: str, haystack: str) -> str:
    """Mirror ChairLift's ReportIssueURL: rewrite the aggregate link to the
    booted image's own repository; anything else is shown verbatim."""
    if not _is_aggregate_issues_url(configured):
        return configured
    lowered = haystack.lower()
    for needle, repo in REPORT_REPOS:
        if needle in lowered:
            return f"https://github.com/{repo}/issues/new/choose"
    return configured


def image_haystack(context) -> str:
    """image-name + image-ref from the guest's image descriptor, joined the way
    ChairLift's Variant() haystack is. No descriptor (or unparsable output)
    yields "", which classifies as unknown, as ChairLift does."""
    out, rc = base.run_ssh(context, READ_IMAGE)
    assert rc == 0, f"could not read image descriptor (rc={rc}): {out[-500:]}"
    try:
        info = json.loads(out)
    except ValueError:
        return ""
    if not isinstance(info, dict):
        return ""
    name = info.get("image-name")
    ref = info.get("image-ref")
    if (name is not None and not isinstance(name, str)) or (ref is not None and not isinstance(ref, str)):
        return ""
    return f"{name or ''} {ref or ''}"


def configured_links(text: str) -> dict[str, str]:
    """``website``/``issues``/``chat`` -> URL from the configuration text (first of each key)."""
    links: dict[str, str] = {}
    for line in text.splitlines():
        match = LINK_LINE.match(line)
        if match and match.group(1) not in links:
            links[match.group(1)] = match.group(2).strip("'\"")
    return links


def read_configuration(context) -> tuple[str, str]:
    out, rc = base.run_ssh(context, READ_CONFIG)
    first, _, text = out.partition("\n")
    assert rc == 0 and first.startswith("file="), f"could not read Control Center's configuration (rc={rc}): {out[-500:]}"
    path = first.removeprefix("file=")
    assert path != "none", f"none of {CONFIG_FILES} exists, so Control Center shows no help links"
    return path, text


@step("The help links are the ones this image's Control Center configuration names")
def help_links_match_the_configuration(context) -> None:
    path, text = read_configuration(context)
    links = configured_links(text)
    if links.get("issues") and _is_aggregate_issues_url(links["issues"]):
        links = {**links, "issues": report_issue_url(links["issues"], image_haystack(context))}
    expected = [(title, links[key]) for key, title in HELP_LINKS if links.get(key)]
    assert expected, f"{path} names no help link (website, issues or chat)"
    nav.group_lists_the_rows(context, HELP_GROUP, ", ".join(title for title, _ in expected))
    for title, url in expected:
        nav.row_says(context, title, url)
    print(f"CHAIRLIFT help: the links are the ones {path} names: {expected}", flush=True)


@step("This system has no previous version to roll back to")
def no_previous_version(context) -> None:
    status = nav.bootc_status(context)
    assert status.get("rollback") is None, (
        f"bootc has a rollback deployment, so this scenario's freshly installed system is not what it expects: "
        f"{status.get('rollback')}"
    )
    print("[chairlift] bootc status: no rollback deployment", flush=True)
