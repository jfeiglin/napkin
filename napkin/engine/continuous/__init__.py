"""The continuous part of a run: what moves between moments, and how each segment is integrated.

- `loop`: the one integration loop of the moving methods: the solver, one accepted step of it with
  its events, and the reads of the step cap inside a step;
- `system`: the step cap of a run, and the context that the closed forms read of it (its formulas);
- `kernels`: the segment classifier and the exact affine and compartment solutions;
- `integrate`: the switches of the rates of a moving set, and where a switch is inside a step;
- `dense`: how a weighted sum of stores moves over a piece of a segment, from the form of its
  solution, which bounds the first contact of a condition on values that turn.
"""
