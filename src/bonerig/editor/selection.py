from dataclasses import dataclass, field


@dataclass
class Selection:
    bone_id: str | None = None
    pivot_id: str | None = None
    image_id: str | None = None
    collider_id: str | None = None  # a floor/wall — exclusive, like images
    bone_ids: set[str] = field(default_factory=set)
    pivot_ids: set[str] = field(default_factory=set)

    def clear(self) -> None:
        self.bone_id = self.pivot_id = self.image_id = self.collider_id = None
        self.bone_ids = set()
        self.pivot_ids = set()

    def select_bone(self, bone_id: str) -> None:
        self.clear()
        self.bone_id = bone_id
        self.bone_ids = {bone_id}

    def set_bones(self, bone_ids, primary: str | None = None) -> None:
        ids = list(bone_ids)
        self.clear()
        self.bone_ids = set(ids)
        self.bone_id = primary if primary in self.bone_ids else (ids[-1] if ids else None)

    # Toggling (Shift/Ctrl-click) keeps the other kind selected, so bones
    # and pivots can be picked up together; only images stay exclusive.
    def toggle_bone(self, bone_id: str) -> None:
        self.image_id = self.collider_id = None
        if bone_id in self.bone_ids:
            self.bone_ids.discard(bone_id)
            self.bone_id = next(iter(self.bone_ids), None)
        else:
            self.bone_ids.add(bone_id)
            self.bone_id = bone_id

    def select_pivot(self, pivot_id: str) -> None:
        self.clear()
        self.pivot_id = pivot_id
        self.pivot_ids = {pivot_id}

    def toggle_pivot(self, pivot_id: str) -> None:
        self.image_id = self.collider_id = None
        if pivot_id in self.pivot_ids:
            self.pivot_ids.discard(pivot_id)
            self.pivot_id = next(iter(self.pivot_ids), None)
        else:
            self.pivot_ids.add(pivot_id)
            self.pivot_id = pivot_id

    def select_image(self, image_id: str) -> None:
        self.clear()
        self.image_id = image_id