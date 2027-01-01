"""What a workflow is, and the checks it must pass before it is saved or run."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .blocks import BLOCKS
from .templates import references

# Names that mean something else inside {{ }}.
RESERVED = {"item", "secrets"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Position(Strict):
    x: float = 0
    y: float = 0


class Block(Strict):
    id: Annotated[str, Field(pattern=r"^[A-Za-z0-9_]{1,64}$")]
    type: str
    settings: dict[str, Any] = {}
    for_each: str | None = Field(
        None, description="A reference to a list. The block runs once for each {{ item }} in it"
    )
    position: Position = Position()


class Connection(Strict):
    source: str
    target: str
    branch: Literal["true", "false"] | None = Field(
        None, description="Which result of an if/else block this connection follows"
    )


class Workflow(Strict):
    name: Annotated[str, Field(min_length=1, max_length=200)]
    enabled: bool = Field(False, description="Whether the schedule is on")
    blocks: list[Block]
    connections: list[Connection] = []

    def block(self, block_id: str) -> Block:
        return next(block for block in self.blocks if block.id == block_id)

    @property
    def trigger(self) -> Block:
        return next(block for block in self.blocks if BLOCKS[block.type].is_trigger)

    def order(self) -> list[Block]:
        """Blocks sorted so that each comes after everything connected into it."""
        waiting = {block.id: 0 for block in self.blocks}
        for connection in self.connections:
            waiting[connection.target] += 1
        ready = [block for block in self.blocks if not waiting[block.id]]
        done = []
        while ready:
            block = ready.pop(0)
            done.append(block)
            for connection in self.connections:
                if connection.source == block.id:
                    waiting[connection.target] -= 1
                    if not waiting[connection.target]:
                        ready.append(self.block(connection.target))
        return done

    @model_validator(mode="after")
    def check(self) -> "Workflow":
        ids = [block.id for block in self.blocks]
        for block in self.blocks:
            if block.type not in BLOCKS:
                raise ValueError(f"{block.id}: there is no block type {block.type!r}")
            if ids.count(block.id) > 1 or block.id in RESERVED:
                raise ValueError(f"{block.id}: this name is already taken")
        triggers = [block.id for block in self.blocks if BLOCKS[block.type].is_trigger]
        if len(triggers) != 1:
            raise ValueError(f"A workflow needs exactly one trigger, and this has {len(triggers)}")
        self._check_connections(ids, triggers[0])

        before: dict[str, set[str]] = {}
        order = self.order()
        if len(order) < len(self.blocks):
            raise ValueError("The connections form a loop")
        for block in order:
            sources = {c.source for c in self.connections if c.target == block.id}
            before[block.id] = sources.union(*(before[source] for source in sources))
            self._check_settings(block, before[block.id])
        return self

    def _check_connections(self, ids: list[str], trigger: str) -> None:
        for connection in self.connections:
            for end in (connection.source, connection.target):
                if end not in ids:
                    raise ValueError(f"A connection points at {end!r}, which does not exist")
            if connection.target == trigger:
                raise ValueError(f"{trigger}: nothing can connect into a trigger")
            splits = self.block(connection.source).type == "condition"
            if splits != (connection.branch is not None):
                raise ValueError(
                    f"{connection.source} to {connection.target}: "
                    + ("choose the true or false branch" if splits else "only if/else has branches")
                )
        for block_id in ids:
            if block_id != trigger and all(c.target != block_id for c in self.connections):
                raise ValueError(f"{block_id}: connect something into this block")

    def _check_settings(self, block: Block, earlier: set[str]) -> None:
        kind = BLOCKS[block.type]
        if block.for_each is not None and (kind.is_trigger or block.type == "condition"):
            raise ValueError(f"{block.id}: this block cannot run for each item")
        known = earlier | {"secrets"} | ({"item"} if block.for_each is not None else set())
        for source, allowed in ((block.settings, known), (block.for_each, earlier)):
            for reference in references(source):
                name = reference.split(".")[0]
                if name not in allowed:
                    raise ValueError(
                        f"{block.id}: {{{{ {reference} }}}} must name a block that comes before it"
                    )
        try:
            kind.settings.model_validate(block.settings)
        except ValidationError as error:
            # A reference has no value yet, so its type can only be checked during a run.
            for problem in error.errors():
                if not any(references(problem["input"])) or problem["type"] == "missing":
                    where = ".".join(map(str, problem["loc"]))
                    raise ValueError(f"{block.id}: {where}: {problem['msg']}") from error
