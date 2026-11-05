# -*- coding: utf-8 -*-
"""Report rendering for the fixture project."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Finding:
    """A single review finding."""

    severity: str
    location: str
    message: str


@dataclass
class Report:
    """A rendered report made of findings."""

    title: str
    findings: list[Finding] = field(default_factory=list)

    def add(self, severity: str, location: str, message: str) -> None:
        """Append a finding."""
        self.findings.append(Finding(severity, location, message))

    def to_markdown(self) -> str:
        """Render the report as Markdown."""
        lines = [f"# {self.title}", ""]
        for finding in self.findings:
            lines.append(f"- [{finding.severity}] `{finding.location}` {finding.message}")
        return "\n".join(lines)

# TODO: this is an uncommitted change for git review testing
