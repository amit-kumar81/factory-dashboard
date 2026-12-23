import math
from dataclasses import dataclass
from datetime import datetime, timezone

STATE_TYPES = {"working", "idle", "absent"}
VALID_EVENT_TYPES = STATE_TYPES | {"product_count"}
FIELDS = {"timestamp", "worker_id", "workstation_id", "event_type", "confidence", "count"}
REQUIRED = {"timestamp", "worker_id", "workstation_id", "event_type"}
MAX_COUNT = 100_000


def parse_timestamp(value):
    """Return an aware UTC datetime. A timestamp with no offset is read as UTC."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO-8601 string")
    try:
        ts = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError(f"Bad timestamp: {value}") from None


@dataclass
class EventIn:
    timestamp: datetime
    worker_id: str
    workstation_id: str
    event_type: str
    confidence: float = 1.0
    count: int = 0

    @classmethod
    def from_json(cls, data):
        """Validate one JSON object. Raises ValueError with a readable message."""
        if not isinstance(data, dict):
            raise ValueError("Each event must be a JSON object")
        missing = REQUIRED - data.keys()
        if missing:
            raise ValueError(f"Missing fields: {', '.join(sorted(missing))}")
        unknown = data.keys() - FIELDS
        if unknown:
            raise ValueError(f"Unknown fields: {', '.join(sorted(unknown))}")

        for key in ("worker_id", "workstation_id", "event_type"):
            if not isinstance(data[key], str):
                raise ValueError(f"{key} must be a string")
        if data["event_type"] not in VALID_EVENT_TYPES:
            raise ValueError(f"Invalid event_type: {data['event_type']}")

        confidence = data.get("confidence", 1.0)
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            raise ValueError("confidence must be a number")
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")

        count = data.get("count", 0)
        if isinstance(count, bool) or not isinstance(count, int):
            raise ValueError("count must be a whole number")
        if not 0 <= count <= MAX_COUNT:
            raise ValueError(f"count must be between 0 and {MAX_COUNT}")

        return cls(
            timestamp=parse_timestamp(data["timestamp"]),
            worker_id=data["worker_id"],
            workstation_id=data["workstation_id"],
            event_type=data["event_type"],
            confidence=float(confidence),
            count=count,
        )
