package scrapper

import (
	"database/sql"
	"encoding/json"
	"fmt"
	"log"
	"strings"
	"sync"

	utils "anu.xxx/colly/schnap/utils"

	"github.com/PuerkitoBio/goquery"
)

type ClevertronicsComAu struct {
	domain          string
	data            map[string]string
	base            string
	catPath         string
	detailPath      string
	titlePath       string
	skuPath         string
	descriptionPath string
	paginationPath  string
	imagePath       string
	brand           string

	sourceTitle       string
	sourceSku         string
	sourceDescription string
	sourceCategory    string
	sourceImages      []string
	pagination        string
	maxConcurent      int
}

func (gsme *ClevertronicsComAu) SetEnv() {
	gsme.domain = "clevertronics.com.au"
	gsme.base = "https://clevertronics.com.au"
	gsme.brand = "Clevertronics"

	gsme.catPath = "div.row div.item_list a"

	gsme.titlePath = ".container h1.text-title-l-blue"

	gsme.descriptionPath = "section.product_features"
	gsme.imagePath = ".mySlides img[alt]"
	gsme.maxConcurent = 5
}

func (gsme ClevertronicsComAu) getDocumentInfo(url string, detailData *utils.SafeMap) error {

	doc, err := utils.GetDocument(url)
	if err != nil {
		fmt.Println("error retrieve detail on "+url+": ", err)
		return err
	}
	var images []string
	var description, imgs string

	doc.Find(gsme.descriptionPath).Each(func(i int, s *goquery.Selection) {
		html := s.Text()
		description += utils.Sanitize(html)
	})

	doc.Find(gsme.imagePath).Each(func(i int, s *goquery.Selection) {
		im, _ := s.Attr("src")
		images = append(images, utils.SetLink(gsme.base, im))
	})

	attachment := []string{}
	doc.Find("a.download-file").Each(func(i int, s *goquery.Selection) {
		attach, _ := s.Attr("download")
		label := s.Text()
		if attach != "" {
			attachment = append(attachment, attach+"#{[en]:"+label+"}")
		}
	})

	imgs = strings.Join(images, ",")

	data := utils.DbData{}

	data.Title = utils.Sanitize(doc.Find(gsme.titlePath).First().Text())
	data.Sku = data.Sku
	description = utils.Sanitize(description)
	data.Brand = strings.Split(strings.Trim(data.Title, " "), " ")[0]

	data.Description = utils.Sanitize(description)
	data.Images = imgs
	data.Attachments = strings.Join(attachment, ",")
	data.Brand = gsme.brand

	doc.Find("div.main-view div.element-item").Each(func(i int, e *goquery.Selection) {
		entry := data
		entry.Sku = e.Find("h3").Text()
		entry.Source = url + "#" + entry.Sku
		entry.Title = entry.Title + " - " + entry.Sku
		entry.Brand = "Clevertronics"
		entry.Description = utils.Sanitize(description + " " + e.Find("p.product_description").Text())
		entry.Images = e.Find("img.product_main_image").AttrOr("src", "")
		entry.Attachments = strings.Join(attachment, ",")

		json, err := json.Marshal(entry)

		if err == nil {
			detailData.Set(entry.Source, string(json))
		} else {
			fmt.Println(err)
		}
	})
	return err
}

func (gsme ClevertronicsComAu) Scrape(db *sql.DB) {

	gsme.SetEnv()

	links, err := gsme.retrieveListCategories()

	if err != nil {
		fmt.Println("get links:", err)
		return
	}

	gsme.retrieveListDetails(links)

	fmt.Println(gsme.domain, " page total:", len(gsme.data))

	batchStoreToDb(gsme.data, db, gsme.domain)
}

func (gsme *ClevertronicsComAu) retrieveListCategories() (list *utils.SafeMap, err error) {
	list = utils.NewSafeMap()
	x := 0
	doc, err := utils.GetDocument(gsme.base)
	if err != nil {
		fmt.Println("initialized error")
		log.Println(err)
		return
	}

	doc.Find(gsme.catPath).Each(func(i int, s *goquery.Selection) {

		utils.Iterate(&x)
		href, _ := s.Attr("href")
		href = utils.SetLink(gsme.base, href)
		list.Set(href, href)
	})

	fmt.Println(gsme.domain, " links:", x, ", pages:", len(list.Data))
	return
}

func (gsme *ClevertronicsComAu) retrieveListDetails(pages *utils.SafeMap) {
	x := 0
	errs := []error{}
	results := utils.NewSafeMap()
	waitChan := make(chan struct{}, gsme.maxConcurent)

	mapMutex := sync.RWMutex{}
	for _, v := range pages.Data {
		waitChan <- struct{}{}
		go func() {
			mapMutex.Lock()
			err := gsme.getDocumentInfo(utils.SetLink(gsme.base, v), results)
			if err != nil {
				errs = append(errs, err)
			}
			mapMutex.Unlock()
			<-waitChan
		}()
		utils.Iterate(&x)
	}

	for i := 0; i < cap(waitChan); i++ {
		waitChan <- struct{}{}
	}
	gsme.data = results.Data

}

func MainClevertronicsComAu(db *sql.DB, wg *sync.WaitGroup) {
	defer wg.Done()
	var c ClevertronicsComAu
	c.Scrape(db)

}
