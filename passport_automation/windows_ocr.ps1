param(
    [Parameter(Mandatory = $true)]
    [string]$ImagePath
)

$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Runtime.WindowsRuntime

$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$null = [WindowsRuntimeSystemExtensions]

$awaiter = [WindowsRuntimeSystemExtensions].GetMember('GetAwaiter', 'Method', 'Public,Static') |
    Where-Object { $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } |
    Select-Object -First 1

function Invoke-Async {
    param(
        [Parameter(Mandatory = $true)]
        [object]$AsyncTask,

        [Parameter(Mandatory = $true)]
        [Type]$As
    )

    $awaiter.MakeGenericMethod($As).Invoke($null, @($AsyncTask)).GetResult()
}

function Get-OcrEngine {
    $preferredTags = @("ru-RU", "ru", "en-US")
    $available = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages)

    foreach ($tag in $preferredTags) {
        $language = $available | Where-Object {
            $_.LanguageTag -eq $tag -or $_.LanguageTag.StartsWith("$tag-")
        } | Select-Object -First 1
        if ($language) {
            $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
            if ($engine) {
                return $engine
            }
        }
    }

    $profileEngine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($profileEngine) {
        return $profileEngine
    }

    throw "Windows OCR engine is not available. Install the required OCR language pack."
}

function Get-LineBounds {
    param(
        [Parameter(Mandatory = $true)]
        $Words
    )

    $left = [double]::PositiveInfinity
    $top = [double]::PositiveInfinity
    $right = [double]::NegativeInfinity
    $bottom = [double]::NegativeInfinity

    foreach ($word in $Words) {
        $rect = $word.BoundingRect
        $left = [Math]::Min($left, [double]$rect.X)
        $top = [Math]::Min($top, [double]$rect.Y)
        $right = [Math]::Max($right, [double]($rect.X + $rect.Width))
        $bottom = [Math]::Max($bottom, [double]($rect.Y + $rect.Height))
    }

    if ([double]::IsInfinity($left) -or [double]::IsInfinity($top)) {
        return @{
            x = 0
            y = 0
            width = 0
            height = 0
        }
    }

    return @{
        x = $left
        y = $top
        width = [Math]::Max(0, $right - $left)
        height = [Math]::Max(0, $bottom - $top)
    }
}

$resolvedPath = (Resolve-Path $ImagePath).Path
$ocrEngine = Get-OcrEngine
$storageFile = Invoke-Async ([Windows.Storage.StorageFile]::GetFileFromPathAsync($resolvedPath)) ([Windows.Storage.StorageFile])
$stream = Invoke-Async ($storageFile.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Invoke-Async ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Invoke-Async ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$result = Invoke-Async ($ocrEngine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])

$lines = foreach ($line in $result.Lines) {
    $bounds = Get-LineBounds -Words $line.Words
    [PSCustomObject]@{
        text = $line.Text
        confidence = 1.0
        x = $bounds.x
        y = $bounds.y
        width = $bounds.width
        height = $bounds.height
    }
}

if ($null -eq $lines) {
    @() | ConvertTo-Json -Compress -Depth 4
}
else {
    @($lines) | ConvertTo-Json -Compress -Depth 4
}
