package web

import (
	"net/http"

	"github.com/gin-gonic/gin"
)

type ViewerController struct{}

func (ctrl *ViewerController) Index() gin.HandlerFunc {
	return func(ctx *gin.Context) {
		ctx.HTML(http.StatusOK, "pages/get-all-product", gin.H{})
	}
}

func (ctrl *ViewerController) GetProduct() gin.HandlerFunc {
	return func(ctx *gin.Context) {
		ctx.HTML(http.StatusOK, "pages/get-product", gin.H{
			"id": ctx.Param("id"),
		})
	}
}
