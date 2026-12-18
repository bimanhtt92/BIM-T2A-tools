# -*- coding: utf-8 -*-
from Autodesk.Revit.DB import (Transaction, TransactionStatus, IFailuresPreprocessor,
                               FailureProcessingResult, FailureSeverity)


class _SwallowWarnings(IFailuresPreprocessor):
    def PreprocessFailures(self, fa):
        for msg in list(fa.GetFailureMessages()):
            if msg.GetSeverity() == FailureSeverity.Warning:
                fa.DeleteWarning(msg)
        return FailureProcessingResult.Continue


def run_tx(doc, name, fn, *args):
    """Run fn inside one transaction. Returns (ok, result). ok=False means Revit rolled it back."""
    t = Transaction(doc, name)
    t.Start()
    opts = t.GetFailureHandlingOptions()
    opts.SetFailuresPreprocessor(_SwallowWarnings())
    t.SetFailureHandlingOptions(opts)
    try:
        result = fn(*args)
    except Exception:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        raise
    ok = t.Commit() == TransactionStatus.Committed
    return ok, result
