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

type GafcontrolComAu struct {
	domain          string
	data            map[string]string
	base            string
	catBucket       string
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

func (gsme *GafcontrolComAu) SetEnv() {
	gsme.domain = "www.gafcontrol.com.au"
	gsme.base = "https://www.gafcontrol.com.au"
	gsme.catBucket = "https://www.gafcontrol.com.au/shop/category/audio-and-clocks/the-vq-audio-collection/10654"
	gsme.catPath = "ul.categoryMenu ul li a"
	gsme.detailPath = "div.cartThumbs a"
	gsme.titlePath = "div.itemMainInfo h1"
	gsme.skuPath = "div.itemShortDesc"
	gsme.paginationPath = ".pagination"
	gsme.descriptionPath = ".itemDesc"
	gsme.imagePath = "div.itemImage"
	gsme.maxConcurent = 5
}

func (gsme GafcontrolComAu) getDocumentInfo(url string, detailData *utils.SafeMap) error {

	categories := strings.Split(strings.Split(url, "#")[1], "/")
	url = strings.Split(url, "#")[0]
	category := strings.Join(utils.PopString(&categories), " > ")

	doc, err := utils.GetDocument(url)
	if err != nil {
		fmt.Println("error retrieve detail on "+url+": ", err)
		return err
	}
	var images []string
	var sku, description, imgs string
	doc.Find(gsme.skuPath).Each(func(i int, s *goquery.Selection) {
		sku = s.Text()
	})

	doc.Find(gsme.descriptionPath).Each(func(i int, s *goquery.Selection) {
		html := s.Text()
		description += utils.Sanitize(html)
	})

	var attachments []string
	doc.Find(gsme.descriptionPath + " a").Each(func(i int, s *goquery.Selection) {
		href, _ := s.Attr("href")
		if utils.GetLastSplitBy(href, ".") != "pdf" {
			return
		}

		label := s.Text()
		attachments = append(attachments, utils.SetLink(gsme.base, href)+"#{[en]:"+label+"}")
	})

	doc.Find(gsme.imagePath).Each(func(i int, s *goquery.Selection) {
		im, _ := s.Attr("href")
		images = append(images, utils.SetLink(gsme.base, im))
	})

	imgs = strings.Join(images, ",")

	data := utils.DbData{}
	data.Source = url

	data.Sku = utils.Sanitize(strings.ReplaceAll(strings.ReplaceAll(sku, "Model Code:", ""), " ", ""))
	if data.Sku == "" {
		urls := strings.Split(url, "/")
		data.Sku = urls[len(urls)-1]
	}

	data.Attachments = strings.Join(attachments, ",")
	data.Title = doc.Find(gsme.titlePath).Text() + " " + doc.Find(gsme.skuPath).Text()

	data.Brand = strings.Split(strings.Trim(data.Title, " "), " ")[0]

	data.Description = "category path: " + category + " , description:" + utils.Sanitize(description)
	data.Images = imgs
	data.Synced = 0

	json, err := json.Marshal(data)

	if err == nil {
		detailData.Set(url, string(json))
	} else {
		fmt.Println(err)
	}

	return err
}

func (gsme GafcontrolComAu) collectCategoryLinks(url string, urls *utils.SafeMap, wg *sync.WaitGroup) {
	defer wg.Done()

	var err error

	doc, err := utils.GetDocument(url)
	if err == nil {
		paged := "1"
		doc.Find(gsme.paginationPath + " a").Each(func(i int, s *goquery.Selection) {
			paged = strings.ReplaceAll(s.Text(), " ", "")
		})

		if paged != "1" {
			fmt.Println(url, ", paged:", paged, ", err:", err)
		}

		category := strings.Split(url, "category/")[1]

		doc.Find(gsme.detailPath).Each(func(i int, s *goquery.Selection) {
			href, _ := s.Attr("href")
			if _, exist := urls.Data[href]; exist {
				return
			}
			urls.Set(href, href+"#"+category)
		})
		return
	}

	log.Println("cat_err: ", err)
}

func (gsme GafcontrolComAu) Scrape(db *sql.DB) {

	gsme.SetEnv()

	cats, err := gsme.retrieveListCategories()

	if err != nil {
		fmt.Println("get cats:", err)
		return
	}

	gsme.retrieveListDetails(cats)

	fmt.Println(gsme.domain, " page total:", len(gsme.data))

	batchStoreToDb(gsme.data, db, gsme.domain)
}

func (gsme *GafcontrolComAu) retrieveListCategories() (list *utils.SafeMap, err error) {
	list = utils.NewSafeMap()
	x := 0
	doc, err := utils.GetDocument(gsme.catBucket)
	if err != nil {
		log.Println(err)
		return
	}

	var wg sync.WaitGroup
	doc.Find(gsme.catPath).Each(func(i int, s *goquery.Selection) {
		wg.Add(1)
		utils.Iterate(&x)
		href, _ := s.Attr("href")
		href = utils.SetLink(gsme.base, href)
		if href == gsme.catBucket { // skip the parent, straight to subcategories
			wg.Done()
			return
		}
		gsme.collectCategoryLinks(href, list, &wg)
	})
	wg.Wait()
	fmt.Println(gsme.domain, " cats:", x, ", pages:", len(list.Data))
	return
}

func (gsme *GafcontrolComAu) retrieveListDetails(pages *utils.SafeMap) {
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

func MainGafcontrolComAu(db *sql.DB, wg *sync.WaitGroup) {
	defer wg.Done()
	var c GafcontrolComAu
	c.Scrape(db)
}
