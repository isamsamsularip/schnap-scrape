package utils

import (
	"fmt"
	"log"
	"net/http"
	"strings"

	"sync"

	"github.com/PuerkitoBio/goquery"

	"github.com/joho/godotenv"
)

type LoginPageData struct {
	ErrorMessage string
}

func LoadEnv() {
	err := godotenv.Load()
	if err != nil {
		log.Fatalf("Error loading .env file: %v", err)
	}
}

func Iterate(x *int) int {
	*x++
	return *x
}

func Last(strings []string) string {
	return strings[len(strings)-1]
}

func GetDocument(url string) (body goquery.Document, err error) {
	var resp = goquery.Document{}

	client := &http.Client{}
	req, _ := http.NewRequest("GET", url, nil)
	req.Header.Add("User-Agent", `Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/39.0.2171.27 Safari/537.36`)
	res, err := client.Do(req)

	if err != nil {
		log.Println(err)
		return
	}
	defer res.Body.Close()

	if res.StatusCode != 200 {
		return resp, fmt.Errorf("status code error: %d %s", res.StatusCode, res.Status)
	}
	doc, errbody := goquery.NewDocumentFromReader(res.Body)
	if errbody != nil {
		return resp, errbody
	}
	return *doc, nil
}

func SetLink(base, href string) string {
	href = strings.Replace(href, base, "", -1)
	return base + href
}

func GetLastSplitBy(str string, sep string) string {
	split := strings.Split(str, sep)
	if len(split) > 0 {
		return split[len(split)-1]
	}
	return ""
}

type SafeMap struct {
	mu   sync.Mutex
	Data map[string]string
}

func NewSafeMap() *SafeMap {
	return &SafeMap{
		Data: make(map[string]string),
	}
}

func (sm *SafeMap) Set(key, value string) {
	sm.mu.Lock()
	defer sm.mu.Unlock()
	sm.Data[key] = value
}

func (sm *SafeMap) Get(key string) (string, bool) {
	sm.mu.Lock()
	defer sm.mu.Unlock()
	value, ok := sm.Data[key]
	return value, ok
}

func (sm *SafeMap) Delete(key string) {
	sm.mu.Lock()
	defer sm.mu.Unlock()
	delete(sm.Data, key)
}

func PopString(l *[]string) []string {
	length := len(*l)
	*l = (*l)[:length-1]
	return *l
}
