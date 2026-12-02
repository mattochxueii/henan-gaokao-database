"""Replay bounded scalar Python/SymPy expressions supplied as adjudication evidence."""
import ast
import operator
import re
import sympy

from gaokao import require


def evaluate(expression):
    require(len(expression)<=500,"验算表达式过长")
    try:
        tree = ast.parse(expression,mode="eval")
    except SyntaxError as exc:
        raise ValueError("验算表达式语法错误") from exc
    require(sum(1 for _ in ast.walk(tree))<=70,"验算表达式过于复杂")
    ops = {ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,
           ast.Pow:operator.pow,ast.Eq:operator.eq}
    functions = {"sqrt":sympy.sqrt,"Rational":sympy.Rational,"simplify":sympy.simplify,
                 "abs":abs,"sin":sympy.sin,"cos":sympy.cos}
    def visit(node):
        if isinstance(node,ast.Constant) and type(node.value) in (int,float) and abs(node.value)<=10**10:
            return sympy.sympify(node.value)
        if isinstance(node,ast.Name) and re.fullmatch("[a-z]",node.id):
            return sympy.Symbol(node.id)
        if isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.USub,ast.UAdd)):
            value = visit(node.operand)
            return -value if isinstance(node.op,ast.USub) else value
        if isinstance(node,ast.BinOp) and type(node.op) in ops:
            a,b = visit(node.left),visit(node.right)
            if isinstance(node.op,ast.Pow):
                require(b.is_Integer and abs(b)<=12 and a.count_ops()<8,"指数超出可复算范围")
            result = ops[type(node.op)](a,b)
            require(len(str(result))<=500,"验算结果过大")
            return result
        if isinstance(node,ast.Compare) and len(node.ops)==1 and isinstance(node.ops[0],ast.Eq):
            return visit(node.left)==visit(node.comparators[0])
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in functions:
            require(not node.keywords and 1<=len(node.args)<=2,"验算参数无效")
            return functions[node.func.id](*(visit(a) for a in node.args))
        raise ValueError("请提供可独立复算的代数表达式")
    return str(visit(tree.body))
