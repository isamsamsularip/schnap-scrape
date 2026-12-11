package scrapper

import (
	"bytes"
	"fmt"
	"os"
	"os/exec"
	"strings"

	"anu.xxx/colly/app/models"
)

func RunPythonWithVenv(script string, args []string) (res models.OsOut, err error) {
	// Path to your Python virtual environment's activation script
	venvPath := "./venv/bin/activate"
	pythonPath := "python3"
	scriptPath := "./py/" + script

	// Command to run the Python script
	cmd := exec.Command("bash", "-c", fmt.Sprintf("source %s && %s %s %s", venvPath, pythonPath, scriptPath, strings.Join(args, " ")))

	// Optional: Set environment variables
	cmd.Env = append(os.Environ())

	// Capture the output
	var out, stderr bytes.Buffer

	res = models.OsOut{}
	cmd.Stdout = &out
	cmd.Stderr = &stderr

	res = models.OsOut{}
	// Run the command
	err = cmd.Run()
	if err != nil {
		fmt.Printf("Error: %v\n", err)
		fmt.Printf("Stderr: %s\n", stderr.String())
		return
	}

	res.Stdout = cmd.Stdout
	res.Stderr = cmd.Stderr
	res.Out = []byte(out.String())

	// Print the output
	fmt.Printf("Output: %s\n", out.String())
	return
}
