// Command metadata emits source positions for coverage and duplicate detection.
package main

import (
	"encoding/json"
	"fmt"
	"go/ast"
	"go/parser"
	"go/scanner"
	"go/token"
	"os"
	"strings"
)

type location struct {
	Start int
	End   int
}
type lexeme struct {
	Line int
	Text string
}
type source struct {
	File       string
	Lines      []int
	Statements int
	Funcs      []int
	Conditions []location
	Tokens     []lexeme
}

func (s *source) describe(f *token.File, n ast.Node) {
	line := f.Line(n.Pos())
	switch node := n.(type) {
	case *ast.FuncDecl, *ast.FuncLit:
		s.Funcs = append(s.Funcs, line)
	case *ast.IfStmt:
		s.condition(f, node.Cond)
		s.Lines = append(s.Lines, line)
	case *ast.ForStmt:
		if node.Cond == nil {
			panic("loop requires a measurable condition")
		}
		s.condition(f, node.Cond)
		s.Lines = append(s.Lines, line)
	case *ast.RangeStmt, *ast.SwitchStmt, *ast.TypeSwitchStmt, *ast.SelectStmt:
		panic("extend branch measurement for " + s.File)
	case *ast.BlockStmt:
		// Go counts the initializer as part of its if, not a second statement.
		s.Statements += len(node.List)
	case *ast.EmptyStmt:
		return
	case ast.Stmt:
		s.Lines = append(s.Lines, line)
	}
}

func (s *source) condition(f *token.File, expr ast.Expr) {
	s.Conditions = append(s.Conditions, location{f.Offset(expr.Pos()), f.Offset(expr.End())})
	binary, ok := ast.Unparen(expr).(*ast.BinaryExpr)
	if ok && (binary.Op == token.LOR || binary.Op == token.LAND) {
		s.condition(f, binary.X)
		s.condition(f, binary.Y)
	}
}

func read(name string) source {
	data, err := os.ReadFile(name)
	if err != nil {
		panic(err)
	}
	set := token.NewFileSet()
	tree, err := parser.ParseFile(set, name, data, 0)
	if err != nil {
		panic(err)
	}
	f := set.File(tree.Pos())
	result := source{File: name}
	ast.Inspect(tree, func(n ast.Node) bool {
		if n != nil && !strings.HasSuffix(name, "_test.go") {
			result.describe(f, n)
		}
		return true
	})
	var lex scanner.Scanner
	lex.Init(f, data, nil, 0)
	for {
		pos, kind, lit := lex.Scan()
		if kind == token.EOF {
			break
		}
		if lit == "" {
			lit = kind.String()
		}
		result.Tokens = append(result.Tokens, lexeme{f.Line(pos), lit})
	}
	return result
}

func main() {
	out := json.NewEncoder(os.Stdout)
	for _, file := range os.Args[1:] {
		if err := out.Encode(read(file)); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
	}
}
