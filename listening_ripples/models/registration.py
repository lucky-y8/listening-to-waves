"""Short-lived registration challenges and per-sender rate limits."""

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from listening_ripples.extensions.db_extension import Base


class RegistrationChallenge(Base):
    __tablename__ = "registration_challenge"

    bucket: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[int]
    sends: Mapped[int]
    last_sent: Mapped[int] = mapped_column(index=True)
    nonce: Mapped[str | None] = mapped_column(String(32))
    digest: Mapped[str | None] = mapped_column(String(64))
    expires: Mapped[int | None]
    remaining: Mapped[int | None]
