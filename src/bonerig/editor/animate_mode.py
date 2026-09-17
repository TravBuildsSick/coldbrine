from .tools import Tool


class AnimateMode:
    name = "Animate"
    allows_structure_changes = False
    allows_pose_changes = True

    def can_use(self, tool: Tool) -> bool:
        # Posing is done with the Select tool only — drag pivots/bones, rotate via inspector.
        return tool is Tool.SELECT
