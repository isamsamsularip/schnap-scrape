package utils

import (
	"bytes"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strings"
	"sync"

	"anu.xxx/colly/app/models"
)

func RunPythonWithVenv(script string, args []string, wg *sync.WaitGroup) (res models.OsOut, err error) {
	defer wg.Done()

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

func RunPythonTorchServer(host string, port string) (stdout io.ReadCloser, stderr io.ReadCloser, cmd *exec.Cmd, err error) {
	// Start the Python server
	scriptPath := "-u ./py/pyserver.py" // Use `-u` to disable buffering
	venvPath := "./venv/bin/activate"
	pythonPath := "python3"
	args := []string{host, port}

	// Command to run the Python script
	cmd = exec.Command("bash", "-c", fmt.Sprintf("source %s && %s %s %s", venvPath, pythonPath, scriptPath, strings.Join(args, " ")))

	// Get the stdout and stderr pipes
	stdout, err = cmd.StdoutPipe()
	if err != nil {
		fmt.Println("Error creating stdout pipe:", err)
		return
	}
	stderr, err = cmd.StderrPipe()
	if err != nil {
		fmt.Println("Error creating stderr pipe:", err)
		return
	}

	// Start the Python process
	if err = cmd.Start(); err != nil {
		fmt.Println("Error starting Python process:", err)
		return
	}

	fmt.Println("Python process started.")
	return
}
