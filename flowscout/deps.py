"""Dependency bundle shared by the service layer and graph nodes."""
import sqlite3
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from flowscout.cache import PageCache
from flowscout.llm import LLM
from flowscout.segments import SegmentConfig

if TYPE_CHECKING:  
    from flowscout.catalog.build import FlowcodeCatalog


@dataclass
class Deps:
    llm: LLM
    conn: sqlite3.Connection
    cache: PageCache
    catalog: "FlowcodeCatalog | None"
    segment: SegmentConfig
    offline: bool = False
    people_providers: list = field(default_factory=list)  # optional enrichment (flowscout/enrichment.py)
