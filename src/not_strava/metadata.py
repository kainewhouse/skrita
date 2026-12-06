"""User-controlled metadata layered over immutable decoded recordings."""

from pydantic import Field, field_validator

from not_strava.models import Activity, Model

# Explicit categories prevent a typo from silently creating a new record class.
# Decoder output can retain additional source categories without losing information.
SPORTS = (
    "other",
    "running",
    "indoor_running",
    "cycling",
    "indoor_cycling",
    "e_cycling",
    "walking",
    "hiking",
    "swimming",
    "rowing",
    "indoor_rowing",
    "cross_country_skiing",
    "alpine_skiing",
    "snowboarding",
    "snowshoeing",
)


class ConflictError(ValueError):
    """The caller's input snapshot has changed; reload before applying an edit."""


class MetadataPatch(Model):
    expected_revision: int = Field(ge=0)
    # Absent means unchanged; null explicitly restores the decoded source value.
    name: str | None = Field(default=None, min_length=1, max_length=200)
    sport: str | None = None

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, value):
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("Activity name must not be blank")
        return value

    @field_validator("sport")
    @classmethod
    def known_sport(cls, value):
        if value is not None and value not in SPORTS:
            raise ValueError("Choose a supported sport category")
        return value


def effective_activity(activity: Activity, row: dict) -> Activity:
    """Shallow copy is safe: only name/sport change, samples are never mutated."""
    return activity.model_copy(update={"name": row["name"], "sport": row["sport"]})
