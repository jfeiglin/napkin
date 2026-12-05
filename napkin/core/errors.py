"""The error of an expression, and how a message writes a number (`digits`)."""


class ExpressionError(ValueError):
    pass


def digits(number):
    """A number as a message writes it, a time above all: the digits that tell it from every other float
    (`repr`), with no `.0` after a whole number (`5`, `5.000000000000001`, `1e-08`). `:g` writes two
    times one rounding apart alike."""
    return repr(float(number)).removesuffix('.0')
