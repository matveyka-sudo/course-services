from sqlalchemy import event, inspect, select
from sqlalchemy.orm import joinedload, selectinload

from src.core.config import DatabaseSettings
from src.infrastructure.orm.database import ORMDatabase
from src.infrastructure.orm.models import AssignmentModel, CourseModel


async def test_orm_n_plus_one(database_dsn, connection):
    database = ORMDatabase(DatabaseSettings(dsn=database_dsn))
    engine = database.engine.sync_engine
    selects = []

    def count_selects(conn, cursor, statement, params, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    async def load(name, option=None):
        selects.clear()
        query = select(CourseModel).order_by(CourseModel.title)
        if option is not None:
            query = query.options(option)
        async with database.sessions() as session:
            courses = (await session.scalars(query)).unique().all()
            assert len(courses) == 3
            data = {}
            for course in courses:
                unloaded = "assignments" in inspect(course).unloaded
                assert unloaded == (option is None)
                tasks = await course.awaitable_attrs.assignments
                assert "assignments" not in inspect(course).unloaded
                assert len(tasks) == 2
                data[course.id] = sorted((task.id, task.title) for task in tasks)
        print(f"{name}: {len(selects)} SELECT")
        return data, len(selects)

    try:
        async with database.sessions.begin() as session:
            for number in range(3):
                course = CourseModel(title=f"Course {number}", professor_id=1)
                course.assignments = [
                    AssignmentModel(title="First"),
                    AssignmentModel(title="Second"),
                ]
                session.add(course)

        event.listen(engine, "before_cursor_execute", count_selects)
        try:
            lazy, lazy_count = await load("lazy")
            eager, eager_count = await load(
                "selectinload", selectinload(CourseModel.assignments)
            )
            joined, joined_count = await load(
                "joinedload", joinedload(CourseModel.assignments)
            )
        finally:
            event.remove(engine, "before_cursor_execute", count_selects)
        assert lazy == eager == joined
        assert (lazy_count, eager_count, joined_count) == (4, 2, 1)
    finally:
        await database.close()
