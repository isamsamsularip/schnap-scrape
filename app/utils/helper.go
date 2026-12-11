package utils

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"io/ioutil"
	"log"
	"net/http"
	"net/url"
	"strconv"
	"strings"

	"github.com/gin-gonic/gin"
)

func Get(url string) *http.Response {
	// Send a GET request to the endpoint
	response, err := http.Get(url)

	if err != nil {
		fmt.Println("Request failed:", err)
		return nil
	}

	return response
}

func Post(url string, contentType string, requestBody io.Reader) *http.Response {
	// Send a GET request to the endpoint
	response, err := http.Post(url, contentType, requestBody)

	if err != nil {
		fmt.Println("Request failed:", err, url, contentType, requestBody)
		return nil
	}

	return response
}

func Put(url string, contentType string, requestBody io.Reader) *http.Response {
	req, err := http.NewRequest("PUT", url, requestBody)

	if err != nil {
		fmt.Println("Request failed:", err)
		return nil
	}

	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")

	response, err := http.DefaultClient.Do(req)
	if err != nil {
		fmt.Println("Error sending request:", err)
		return nil
	}

	return response
}

func Del(url string) *http.Response {
	req, err := http.NewRequest("DELETE", url, nil)

	if err != nil {
		fmt.Println("Request failed:", err)
		return nil
	}

	response, err := http.DefaultClient.Do(req)
	if err != nil {
		fmt.Println("Error sending request:", err)
		return nil
	}

	return response
}

func GetBody(response *http.Response, strt any) any {
	defer response.Body.Close()

	body, err := ioutil.ReadAll(response.Body)
	if err != nil {
		fmt.Println("Failed to read response body:", err)
	}

	err = json.Unmarshal(body, strt)

	if err != nil {
		fmt.Println("Error:", err)
	}

	return strt
}

func RemoveEmptyQueries(params url.Values) string {
	filteredParams := url.Values{}

	for key, values := range params {
		for _, value := range values {
			if value != "" {
				filteredParams.Add(key, value)
			}
		}
	}

	return filteredParams.Encode()
}

func Pagination(total int64, c *gin.Context) (int, int, int) {
	// Get pagination parameters from query string
	page := c.DefaultQuery("page", "1")         // default to page 1 if not provided
	perPage := c.DefaultQuery("per_page", "10") // default to 10 items per page

	pageInt, err := strconv.Atoi(page)
	if err != nil || pageInt < 1 {
		pageInt = 1
	}

	perPageInt, err := strconv.Atoi(perPage)
	if err != nil || perPageInt < 1 {
		perPageInt = 10
	}

	// Calculate the offset for pagination
	offset := (pageInt - 1) * perPageInt

	return pageInt, perPageInt, offset
}

func PostJson(body any, url string, token string) any {
	payloadBytes, err := json.Marshal(body)

	if err != nil {
		fmt.Println("Error:", err)
	}

	req, err := http.NewRequest("POST", url, bytes.NewBuffer(payloadBytes))

	if err != nil {
		fmt.Println("Error:", err)
	}

	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)

	client := http.DefaultClient
	resp, err := client.Do(req)

	if err != nil {
		fmt.Println("Error:", err)
	}

	var response any
	json.NewDecoder(resp.Body).Decode(&response)

	LogJson(response)

	defer resp.Body.Close()

	return response
}

func LogJson(data any) {
	bytes, err := json.Marshal(data)

	if err != nil {
		log.Println(err)
	}

	log.Println(string(bytes))
}

func ParseForm(ctx *gin.Context) map[string]any {
	input := map[string]any{}
	contentType := ctx.GetHeader("Content-Type")

	if contentType == "application/json" {
		if err := ctx.BindJSON(&input); err != nil {
			ctx.JSON(http.StatusOK, map[string]string{
				"status":  "error",
				"message": err.Error(),
			})
		}
	}

	if contentType == "application/x-www-form-urlencoded" {
		if err := ctx.Request.ParseForm(); err != nil {
			ctx.JSON(http.StatusOK, map[string]string{
				"status":  "error",
				"message": err.Error(),
			})
		}

		input = make(map[string]any)

		for name, values := range ctx.Request.PostForm {
			if !strings.Contains(name, "[]") {
				input[name] = values[0]
			} else {
				// looks complex, but it is needed for make sure the type as any
				newVals := make([]any, len(values))

				for i, s := range values {
					newVals[i] = s
				}

				name = strings.Replace(name, "[]", "", -1)
				input[name] = newVals
			}
		}
	}

	return input
}
