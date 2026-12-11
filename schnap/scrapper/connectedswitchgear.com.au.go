package scrapper

import (
	"database/sql"
	"fmt"
	"log"
	"sync"

	utils "anu.xxx/colly/schnap/utils"

	"github.com/PuerkitoBio/goquery"
)

type ConnectedswitchgearComAu struct {
	data         map[string]string
	base         string
	catPath      string
	detailPath   string
	titlePath    string
	maxConcurent int
}

func (gsme ConnectedswitchgearComAu) getDocumentInfo(url string, detailData *utils.SafeMap) error {

	doc, err := utils.GetDocument(url)
	if err == nil {
		detailData.Set(url, doc.Find(gsme.titlePath).Text())
	} else {
		fmt.Println(err)
	}

	return err
}

func (gsme ConnectedswitchgearComAu) collectCategoryLinks(url string, urls *utils.SafeMap, wg *sync.WaitGroup) {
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

func (gsme *ConnectedswitchgearComAu) SetEnv() {
	// gsme.base = "https://www.gsme.com.au"
	gsme.base = "https://www.matelecaustralia.com.au"
	// gsme.catPath = "ul#example div div ul li a"
	gsme.catPath = ".hs-menu-item a"
	// gsme.detailPath = "li.product_list_item a"
	gsme.detailPath = ".grid-products li a"
	// gsme.titlePath = "h1[itemprop='name']"
	gsme.titlePath = "h1.title"
	gsme.maxConcurent = 5
}

func (gsme ConnectedswitchgearComAu) Scrape(db *sql.DB) {

	gsme.SetEnv()

	cats, err := gsme.retrieveListCategories()

	if err != nil {
		fmt.Println("get cats:", err)
		return
	}

	gsme.retrieveListDetails(cats)

	fmt.Println("total:", len(gsme.data))

	batchStoreToDb(gsme.data, db, gsme.base)
}

func (gsme *ConnectedswitchgearComAu) retrieveListCategories() (list *utils.SafeMap, err error) {
	list = utils.NewSafeMap()
	doc, err := utils.GetDocument(gsme.base)
	if err != nil {
		log.Println(err)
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
	fmt.Println("pages:", len(list.Data))
	return
}

func (gsme *ConnectedswitchgearComAu) retrieveListDetails(pages *utils.SafeMap) {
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

// func batchStoreToDb(data map[string]string, db *sql.DB, hostBase string) {
// 	fmt.Println("storing to db ..")

// 	err := utils.InitTable(db)
// 	if err != nil {
// 		log.Println(err)
// 	}

// 	utils.InsertRecords(db, "gsme.com.au.", data)

// 	fmt.Println("gsme.com.au inserted..! -- ", len(data))
// }

func MainConnectedswitchgearComAu(db *sql.DB) {
	var c ConnectedswitchgearComAu
	c.Scrape(db)
}
