param([switch]$SkipImport)
. "$PSScriptRoot/common.ps1"
Push-Location $ProjectRoot
try {
    Invoke-Native docker build -t reeve:dev -f Dockerfile .
    Invoke-Native docker build -t reeve-dashboard:dev -f dashboard/Dockerfile .
    Invoke-Native docker build -t reeve-wordpress:dev -f docker/wordpress/Dockerfile docker/wordpress
    if (-not $SkipImport) {
        Invoke-Native $K3d image import reeve:dev reeve-dashboard:dev reeve-wordpress:dev --cluster $ClusterName
    }
} finally { Pop-Location }
