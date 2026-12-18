"""One collector per distro. To add a distro: write a collector, then register it here
and in homecoming.distros."""

from __future__ import annotations

from homecoming.collectors.base import Collected, CollectedPatch, CollectError, Collector
from homecoming.collectors.debian import DebianCollector
from homecoming.collectors.fedora import FedoraCollector
from homecoming.collectors.monorepo import AlpineCollector, GentooCollector

__all__ = ["CollectError", "Collected", "CollectedPatch", "Collector", "default_collectors"]


def default_collectors() -> list[Collector]:
    return [DebianCollector(), FedoraCollector(), AlpineCollector(), GentooCollector()]
