"""Typed pipes and filters; a stopped stage always records why it ended the chain."""
from contextlib import nullcontext
from dataclasses import dataclass,field
from typing import Any


@dataclass
class StageResult:
    value: Any
    stop: bool=False
    reason: str | None=None
    trajectory: list=field(default_factory=list)


class Pipeline:
    def __init__(self,filters,stage=None):
        self.filters=filters
        self.stage=stage or (lambda name:nullcontext())

    def run(self,value):
        trajectory=[]
        result=StageResult(value)
        for name,apply in self.filters:
            with self.stage(name):result=apply(result.value)
            if not isinstance(result,StageResult) or result.stop and not result.reason:
                raise ValueError('Each filter returns StageResult; stopping requires a reason.')
            trajectory.append(dict(stage=name,stopped=result.stop,reason=result.reason))
            if result.stop:break
        result.trajectory=trajectory
        return result
