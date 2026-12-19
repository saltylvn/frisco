"""Pure domain layer: no I/O."""

from frisco.domain.transcript import Segment, Speaker, Transcript, merge_channels, verify_quote

__all__ = ["Segment", "Speaker", "Transcript", "merge_channels", "verify_quote"]
