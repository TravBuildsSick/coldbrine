from enum import Enum


class Tool(str, Enum):
    SELECT = "select"
    MARQUEE = "box select"
    BONE = "bone"
    PIN = "pin"
    WALL = "floor/wall"
    MEASURE = "measure"
    IMAGE = "image"