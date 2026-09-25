from .tools import Tool


class AnimateMode:
    name = "Animate"
    allows_structure_changes = False
    allows_pose_changes = True

    def can_use(self, tool: Tool) -> bool:
        # Posing is done with the Select tool — drag pivots/bones, rotate via inspector.
        # Box select only changes the selection, so it is safe here too.
        return tool in (Tool.SELECT, Tool.MARQUEE, Tool.MEASURE)
