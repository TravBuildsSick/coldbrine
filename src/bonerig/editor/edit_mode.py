from .tools import Tool


class EditMode:
    name = "Edit"
    allows_structure_changes = True
    allows_pose_changes = False

    def can_use(self, tool: Tool) -> bool:
        return True