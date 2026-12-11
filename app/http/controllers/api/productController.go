package api

import (
	"anu.xxx/colly/app/models"

	"github.com/gin-gonic/gin"
)

type ProductController struct{}

func (ctrl *ProductController) GetFind() gin.HandlerFunc {
	return func(ctx *gin.Context) {
		model := models.Product{}
		resp := model.Find(ctx)
		ctx.JSON(200, resp)
	}
}

func (ctrl *ProductController) GetFindAll() gin.HandlerFunc {
	return func(ctx *gin.Context) {
		model := models.Product{}
		resp := model.FindAll(ctx)
		ctx.JSON(200, resp)
	}
}

func (ctrl *ProductController) PostInsert() gin.HandlerFunc {
	return func(ctx *gin.Context) {
		models := models.Product{}
		resp := models.PostInsert(ctx)
		ctx.JSON(200, resp)
	}
}

func (ctrl *ProductController) PutUpdate() gin.HandlerFunc {
	return func(ctx *gin.Context) {
		models := models.Product{}
		resp := models.PutUpdate(ctx)
		ctx.JSON(200, resp)
	}
}
