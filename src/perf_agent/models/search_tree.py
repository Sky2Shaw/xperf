"""Tree-structured search state mirroring K-Search §3.3."""
from typing import Literal

from pydantic import BaseModel, Field


class TreeNode(BaseModel):
    node_id: str                              # "<family_id>::<parent_patch_id>"
    family_id: str
    parent_patch_id: str                      # "baseline" for root children
    kind: Literal["open", "closed"]
    intent: str                               # natural-language δ
    V: float = Field(ge=0.0, le=1.0)
    children: list[str] = []                  # list of node_id
    closed_patches: list[str] = []            # non-empty only when kind == "closed"
    created_round: int
    last_updated_round: int


class SearchTree(BaseModel):
    root: str = "root"
    nodes: dict[str, TreeNode]
