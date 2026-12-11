package models

import "io"

type OsOut struct {
	Stdout io.Writer
	Stderr io.Writer
	Out    []byte
}
