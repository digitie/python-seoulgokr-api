"""서울 열린데이터광장 교통정보 provider 라이브러리."""

from .client import SeoulOpenDataClient
from .config import SeoulOpenDataConfig
from .errors import (
    SeoulBookstoreSchemaError,
    SeoulBookstoreSnapshotError,
    SeoulConfigurationError,
    SeoulGokrError,
    SeoulHttpError,
    SeoulParseError,
    SeoulQuotaError,
    SeoulRateLimitError,
    SeoulSchemaDriftError,
    SeoulUpstreamError,
)
from .models import (
    CityData,
    ParkingLot,
    ParkingRealtime,
    SeoulApiResult,
    SeoulBookstore,
    SubwayArrival,
    SubwayPosition,
    TrafficInfo,
)
from .parsers.schema_drift import SeoulSchemaDriftWarning

__all__ = [
    "CityData",
    "ParkingLot",
    "ParkingRealtime",
    "SeoulApiResult",
    "SeoulBookstore",
    "SeoulBookstoreSchemaError",
    "SeoulBookstoreSnapshotError",
    "SeoulConfigurationError",
    "SeoulGokrError",
    "SeoulHttpError",
    "SeoulOpenDataClient",
    "SeoulOpenDataConfig",
    "SeoulParseError",
    "SeoulQuotaError",
    "SeoulRateLimitError",
    "SeoulSchemaDriftError",
    "SeoulSchemaDriftWarning",
    "SeoulUpstreamError",
    "SubwayArrival",
    "SubwayPosition",
    "TrafficInfo",
]
