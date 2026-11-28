import uuid

from sqlalchemy import select

from app.models.user import User
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    async def lock(self, user_id: uuid.UUID) -> None:
        """Lock the user's row until the transaction ends, so per-user checks run one at a time.

        Postgres only; SQLite (tests) ignores FOR UPDATE.
        """
        await self.session.execute(select(User.id).where(User.id == user_id).with_for_update())
