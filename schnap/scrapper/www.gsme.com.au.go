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
	"github.com/microcosm-cc/bluemonday"
)

type GsmeComAu struct {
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
	maxConcurent    int
	brand           string
}

func (gsme GsmeComAu) getDocumentInfo(url string, detailData *utils.SafeMap) error {

	doc, err := utils.GetDocument(url)
	if err != nil {
		fmt.Println("error retrieve detail on "+url+": ", err)
		return err
	}
	var images []string
	var sku, description, imgs string
	sku = utils.Sanitize(doc.Find(gsme.skuPath).Text())

	html, _ := doc.Find(gsme.descriptionPath).Html()
	description += utils.Sanitize(html)

	doc.Find(gsme.imagePath).Each(func(i int, s *goquery.Selection) {
		im, _ := s.Attr("src")
		images = append(images, utils.SetLink(gsme.base, im))
	})

	imgs = strings.Join(images, ",")

	data := utils.DbData{}
	data.Source = url

	blue := bluemonday.NewPolicy()
	description = blue.AllowElements("p").Sanitize(description)

	data.Description = utils.Sanitize(description)
	data.Sku = utils.Sanitize(sku)
	data.Title = utils.Sanitize(doc.Find(gsme.titlePath).Text())
	data.Images = imgs
	data.Brand = gsme.brand
	data.Synced = 0

	json, err := json.Marshal(data)
	if err == nil {
		detailData.Set(url, string(json))
	} else {
		fmt.Println(err)
	}

	return err
}

func (gsme GsmeComAu) collectCategoryLinks(url string, urls *utils.SafeMap, wg *sync.WaitGroup) {
	defer wg.Done()
	var err error

	doc, err := utils.GetDocument(url)
	if err == nil {
		doc.Find(gsme.detailPath).Each(func(i int, s *goquery.Selection) {
			href, _ := s.Attr("href")
			if _, exist := urls.Data[href]; exist {
				return
			}

			urls.Set(href, href)
		})
		return
	}

	log.Println("cat_err: ", err)
}

func (gsme *GsmeComAu) SetEnv() {
	gsme.domain = "www.gsme.com.au"
	gsme.base = "https://www.gsme.com.au"
	gsme.catPath = "ul#example div div ul li a"
	gsme.detailPath = "li.product_list_item a"
	gsme.titlePath = "div.description p:first-child"
	gsme.skuPath = "h1[itemprop='name']"
	gsme.paginationPath = ""
	gsme.descriptionPath = "div.tabs-content section:first-child.content"
	gsme.imagePath = ".carousel-main  img"
	gsme.maxConcurent = 5
	gsme.brand = "Trader"
}

func (gsme GsmeComAu) Scrape(db *sql.DB) {

	gsme.SetEnv()

	cats, err := gsme.retrieveListCategories()

	if err != nil {
		fmt.Println("get cats:", err)
		return
	}

	gsme.retrieveListDetails(cats)

	fmt.Println("total:", len(gsme.data))

	batchStoreToDb(gsme.data, db, gsme.domain)
}

func (gsme *GsmeComAu) retrieveListCategories() (list *utils.SafeMap, err error) {
	list = utils.NewSafeMap()
	doc, err := utils.GetDocument(gsme.base)
	if err != nil {
		log.Println("error retrieve categories on "+gsme.base+": ", err)
		return
	}

	var wg sync.WaitGroup
	doc.Find(gsme.catPath).Each(func(i int, s *goquery.Selection) {
		wg.Add(1)
		href, _ := s.Attr("href")
		href = utils.SetLink(gsme.base, href)
		gsme.collectCategoryLinks(href, list, &wg)

	})
	wg.Wait()
	fmt.Println(gsme.domain, "pages:", len(list.Data))
	return
}

func (gsme *GsmeComAu) retrieveListDetails(pages *utils.SafeMap) {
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
	fmt.Print("loop done:", x, "\r\n")

	fmt.Println("err:", len(errs), "\r\n absorbed:", len(results.Data))
	gsme.data = results.Data

}

func batchStoreToDb(data map[string]string, db *sql.DB, hostBase string) {
	fmt.Println("storing to db ..")

	utils.InsertMysqlRecords(db, hostBase, data)

	fmt.Println(hostBase, " inserted..! -- ", len(data))
}

func MainGsmeComAu(db *sql.DB) {
	var c GsmeComAu
	c.Scrape(db)
}
