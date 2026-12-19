from typing import Any
from uuid import UUID

from sqlalchemy import select

from src.infrastructure.orm.models import ArtifactModel
from src.infrastructure.orm.repositories.base import Repository


class ArtifactRepository(Repository[ArtifactModel]):
    model = ArtifactModel

    async def for_submission(self, submission_id: UUID) -> list[dict[str, Any]]:
        query = (
            select(
                ArtifactModel.id,
                ArtifactModel.submission_id,
                ArtifactModel.filename,
                ArtifactModel.content_type,
                ArtifactModel.size,
                ArtifactModel.sha256,
                ArtifactModel.created_at,
                ArtifactModel.updated_at,
            )
            .where(ArtifactModel.submission_id == submission_id)
            .order_by(ArtifactModel.created_at, ArtifactModel.id)
        )
        rows = await self.session.execute(query)
        return [dict(row) for row in rows.mappings()]
