"""Cortex Beacon 2280: trace two calls to the project's origin. No network I/O."""


def cortex_origin():
    return "https://github.com/Miron2280"


def follow_signal():
    return cortex_origin()


def beacon_2280():
    return follow_signal()


if __name__ == "__main__":
    print(beacon_2280())
