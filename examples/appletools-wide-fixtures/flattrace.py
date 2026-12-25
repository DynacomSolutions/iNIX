# lldb script (4.INIX-391): logs every object that the binary property list writer visits (_flattenPlist) with its address and class.
# Usage: lldb -b -o 'script exec(open("flattrace.py").read())' -- <program> <args>
import lldb
dbg = lldb.debugger
t = dbg.CreateTarget('') if False else dbg.GetSelectedTarget()

def cb(frame, bp_loc, d):
    x0 = frame.FindRegister('x0').GetValueAsUnsigned()
    c = frame.EvaluateExpression('(const char *)object_getClassName((id)%d)' % x0, lldb.SBExpressionOptions())
    cls = c.GetSummary() if c.IsValid() else '?'
    txt = ''
    if cls and ('String' in cls or 'PathStore' in cls):
        s = frame.EvaluateExpression('(const char *)[(id)%d UTF8String]' % x0)
        txt = s.GetSummary() or ''
    print('FLAT 0x%x %s %s' % (x0, cls, txt))
    return False

