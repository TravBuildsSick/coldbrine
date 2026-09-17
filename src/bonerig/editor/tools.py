from enum import Enum


class Tool(str, Enum):
    SELECT = "select"
    BONE = "bone"
    PIN = "pin"
    IMAGE = "image"