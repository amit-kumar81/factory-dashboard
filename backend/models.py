from dataclasses import dataclass, field
from datetime import datetime

VALID_EVENT_TYPES = {"working", "idle", "absent", "product_count"}


@dataclass
class EventIn:
    timestamp: str
    worker_id: str
    workstation_id: str
    event_type: str
    confidence: float = 1.0
    count: int = 0

    def __post_init__(self):
        try:
            datetime.fromisoformat(self.timestamp.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"Bad timestamp: {self.timestamp}")

        if self.event_type not in VALID_EVENT_TYPES:
            raise ValueError(f"Invalid event_type: {self.event_type}")

        if not (0.0 <= float(self.confidence) <= 1.0):
            raise ValueError("confidence must be between 0 and 1")

        if int(self.count) < 0:
            raise ValueError("count must be >= 0")

        # make sure types are right after dataclass init
        self.confidence = float(self.confidence)
        self.count = int(self.count)
