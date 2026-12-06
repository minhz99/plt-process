Attribute VB_Name = "modSankey"
Option Explicit

Private Const SK_CHART_H As Double = 570#
Private Const SK_NODE_W As Double = 68#
Private Const SK_NODE_W_MID As Double = 94#
Private Const SK_LABEL_H As Double = 20#
Private Const SK_NODE_TITLE_FONT As Double = 12
Private Const SK_NODE_TITLE_H As Double = 26#
Private Const SK_LEGEND_FONT As Double = 12.5
Private Const SK_LEGEND_H As Double = 26#
Private Const SK_NODE_VALUE_FONT As Double = 12#
Private Const SK_FLOW_VALUE_FONT As Double = 12#
Private Const SK_FLOW_LABEL_H As Double = 20#
Private Const SK_FLOW_LABEL_GAP As Double = 22#
Private Const SK_GAP_NODE As Double = 30#
Private Const SK_MIN_NODE_H As Double = 17.007874
Private Const SK_MIN_FLOW_H As Double = 3#
Private Const SK_LEGEND_OFFSET As Double = 36#
Private Const SK_SPAN_COL As Double = 400#
Private Const SK_MARGIN_X As Double = 35#
Private Const SK_CURVE_STEPS As Long = 48
Private Type TSankeyData
    StageCount As Long
    MaxNodeCount As Long
    count() As Long
    Label() As String
    Flow() As Double
    InValue() As Double
    OutValue() As Double
    NodeValue() As Double
    Active() As Boolean
    ActiveCount() As Long
    color() As Long
    TotalFlow As Double
    MaxColumnSum As Double
    InputRight As Double
    InputTop As Double
End Type
Private Type TSankeyLayout
    ChartHeight As Double
    flowScale As Double
    MaxStackHeight As Double
    TopY As Double
    StartX As Double
    NodeWidth() As Double
    x() As Double
    nodeHeight() As Double
    NodeY() As Double
    InY() As Double
    OutY() As Double
    InShown() As Double
    OutShown() As Double
End Type
Public Sub RunSankey()
    Dim labelRanges As Collection, matrixRanges As Collection
    Dim firstRange As Range, nextRange As Range, matrixRange As Range
    Dim currentSheet As Worksheet
    Dim refreshed As Long, failed As Long, skipped As Long
    Dim details As String

    On Error GoTo HandleError
    SK_RefreshAll refreshed, failed, skipped, details

    Set labelRanges = New Collection
    Set matrixRanges = New Collection
    Set firstRange = SK_AskRange( _
        "Chon NHAN COT 1 de TAO SANKEY MOI." & vbCrLf & _
        "Cancel = CHI CAP NHAT cac Sankey da tao.")
    If firstRange Is Nothing Then
        SK_RefreshSummary refreshed, failed, skipped, details, False
        Exit Sub
    End If
    SK_ValidateSelection firstRange, Nothing
    If firstRange.Rows.count > 1 And firstRange.Columns.count > 1 Then
        Err.Raise vbObjectError + 500, , "Nhan cot phai la mot hang hoac mot cot."
    End If
    Set currentSheet = firstRange.Worksheet
    labelRanges.Add firstRange

    Do
        Set nextRange = SK_AskRange( _
            "Chon NHAN COT " & CStr(labelRanges.count + 1) & "." & vbCrLf & _
            "Cancel = KET THUC VA VE khi da co it nhat 2 cot.")
        If nextRange Is Nothing Then
            If labelRanges.count < 2 Then
                SK_RefreshSummary refreshed, failed, skipped, details, False
            Else
                SK_Generate labelRanges, matrixRanges
                SK_RefreshSummary refreshed, failed, skipped, details, True
            End If
            Exit Sub
        End If
        SK_ValidateSelection nextRange, currentSheet
        If nextRange.Rows.count > 1 And nextRange.Columns.count > 1 Then
            Err.Raise vbObjectError + 501, , "Nhan cot phai la mot hang hoac mot cot."
        End If

        Set matrixRange = SK_AskRange( _
            "Chon MA TRAN GIA TRI tu cot " & CStr(labelRanges.count) & _
            " den cot " & CStr(labelRanges.count + 1) & "." & vbCrLf & _
            "Hang = nguon, cot = dich (ho tro ma tran chuyen vi)." & vbCrLf & _
            "Cancel = HUY TAO MOI (cac Sankey cu van da cap nhat).")
        If matrixRange Is Nothing Then
            SK_RefreshSummary refreshed, failed, skipped, details, False
            Exit Sub
        End If
        SK_ValidateSelection matrixRange, currentSheet
        SK_CheckDimensions labelRanges(labelRanges.count), nextRange, matrixRange

        labelRanges.Add nextRange
        matrixRanges.Add matrixRange
    Loop

HandleError:
    MsgBox "Loi khi tao Sankey: " & Err.Description, vbExclamation, "Sankey"
End Sub

Private Function SK_AskRange(ByVal promptText As String) As Range
    Dim obj As Range
    On Error Resume Next
    Set obj = Application.InputBox(Prompt:=promptText, _
                                   Title:="Sankey - Chon Range", Type:=8)
    Err.Clear
    On Error GoTo 0
    Set SK_AskRange = obj
End Function

Private Sub SK_ValidateSelection(ByVal selectedRange As Range, ByVal expectedSheet As Worksheet)
    If selectedRange Is Nothing Then Err.Raise vbObjectError + 510, , "Range rong."
    If selectedRange.Areas.count <> 1 Then
        Err.Raise vbObjectError + 511, , "Khong ho tro chon nhieu vung roi rac."
    End If
    If Not expectedSheet Is Nothing Then
        If Not (selectedRange.Worksheet Is expectedSheet) Then
            Err.Raise vbObjectError + 512, , "Tat ca Range phai tren cung worksheet."
        End If
    End If
End Sub

Private Sub SK_CheckDimensions(ByVal sourceLabels As Range, _
                               ByVal destLabels As Range, ByVal matrixRange As Range)
    Dim n1 As Long, n2 As Long
    n1 = sourceLabels.Cells.count
    n2 = destLabels.Cells.count
    If Not ((matrixRange.Rows.count = n1 And matrixRange.Columns.count = n2) Or _
            (matrixRange.Rows.count = n2 And matrixRange.Columns.count = n1)) Then
        Err.Raise vbObjectError + 513, , _
            "Sai kich thuoc ma tran " & matrixRange.Address(False, False) & _
            ". Can " & n1 & "x" & n2 & " (hoac " & n2 & "x" & n1 & ")."
    End If
End Sub

Private Sub SK_LoadData(ByVal labelRanges As Collection, ByVal matrixRanges As Collection, _
                        ByRef data As TSankeyData, ByRef ws As Worksheet)
    Dim st As Long, g As Long, i As Long, j As Long
    Dim a As Range, m As Range, cell As Range
    Dim nRows As Long, nCols As Long
    Dim flip As Boolean
    Dim raw As Variant, matrixData As Variant
    Dim context As String, flowV As Double, sumV As Double

    If labelRanges Is Nothing Or matrixRanges Is Nothing Then
        Err.Raise vbObjectError + 601, , "Collection nhan hoac ma tran khong hop le."
    End If
    data.StageCount = labelRanges.count
    If data.StageCount < 2 Or matrixRanges.count <> data.StageCount - 1 Then
        Err.Raise vbObjectError + 602, , "Can it nhat 2 cot nhan; so ma tran = so cot - 1."
    End If

    Set a = labelRanges(1)
    If a Is Nothing Then Err.Raise vbObjectError + 603, , "Vung nhan dau tien rong."
    Set ws = a.Worksheet
    data.InputTop = a.Top
    data.InputRight = a.Left + a.Width
    ReDim data.count(1 To data.StageCount)
    For st = 1 To data.StageCount
        Set a = labelRanges(st)
        SK_CheckSingleRange a, ws, True
        data.count(st) = a.Cells.count
        If data.count(st) > data.MaxNodeCount Then data.MaxNodeCount = data.count(st)
        If a.Top < data.InputTop Then data.InputTop = a.Top
        If a.Left + a.Width > data.InputRight Then data.InputRight = a.Left + a.Width
    Next st

    ReDim data.Label(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim data.Flow(1 To data.StageCount - 1, 1 To data.MaxNodeCount, 1 To data.MaxNodeCount)
    ReDim data.InValue(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim data.OutValue(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim data.NodeValue(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim data.Active(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim data.ActiveCount(1 To data.StageCount)
    ReDim data.color(1 To data.StageCount, 1 To data.MaxNodeCount)

    For st = 1 To data.StageCount
        Set a = labelRanges(st)
        i = 0
        For Each cell In a.Cells
            i = i + 1
            If IsError(cell.value) Then
                Err.Raise vbObjectError + 604, , "Nhan loi tai " & cell.Address(External:=True)
            End If
            data.Label(st, i) = Trim$(CStr(cell.value))
            If Len(data.Label(st, i)) = 0 Then data.Label(st, i) = "(" & st & "." & i & ")"
        Next cell
    Next st

    For g = 1 To data.StageCount - 1
        Set m = matrixRanges(g)
        SK_CheckSingleRange m, ws, False
        SK_CheckDimensions labelRanges(g), labelRanges(g + 1), m
        nRows = m.Rows.count
        nCols = m.Columns.count
        flip = (nRows <> data.count(g) Or nCols <> data.count(g + 1))
        SK_TrackRangeBounds data, m
        matrixData = m.Value2

        For i = 1 To data.count(g)
            For j = 1 To data.count(g + 1)
                raw = SK_MatrixCell(matrixData, nRows, nCols, flip, i, j)
                context = "cap " & g & " ('" & data.Label(g, i) & "' -> '" & data.Label(g + 1, j) & "')"
                flowV = SK_ReadNumber(raw, context)
                data.Flow(g, i, j) = flowV
                data.OutValue(g, i) = data.OutValue(g, i) + flowV
                data.InValue(g + 1, j) = data.InValue(g + 1, j) + flowV
                data.TotalFlow = data.TotalFlow + flowV
            Next j
        Next i
    Next g
    If data.TotalFlow <= 0# Then
        Err.Raise vbObjectError + 606, , "Tong luong phai lon hon 0."
    End If

    For st = 1 To data.StageCount
        sumV = 0#
        For i = 1 To data.count(st)
            If data.InValue(st, i) >= data.OutValue(st, i) Then
                data.NodeValue(st, i) = data.InValue(st, i)
            Else
                data.NodeValue(st, i) = data.OutValue(st, i)
            End If
            If data.NodeValue(st, i) > 0# Then
                data.Active(st, i) = True
                data.ActiveCount(st) = data.ActiveCount(st) + 1
                sumV = sumV + data.NodeValue(st, i)
            End If
        Next i
        If sumV > data.MaxColumnSum Then data.MaxColumnSum = sumV
    Next st

    SK_AssignPaletteColors data
End Sub

Private Sub SK_TrackRangeBounds(ByRef data As TSankeyData, ByVal r As Range)
    If r.Top < data.InputTop Then data.InputTop = r.Top
    If r.Left + r.Width > data.InputRight Then data.InputRight = r.Left + r.Width
End Sub

Private Function SK_MatrixCell(ByRef matrix As Variant, ByVal nRows As Long, _
                               ByVal nCols As Long, ByVal trans As Boolean, _
                               ByVal i As Long, ByVal j As Long) As Variant
    If nRows = 1 And nCols = 1 Then
        SK_MatrixCell = matrix
    ElseIf trans Then
        SK_MatrixCell = matrix(j, i)
    Else
        SK_MatrixCell = matrix(i, j)
    End If
End Function

Private Sub SK_CheckSingleRange(ByVal r As Range, ByVal ws As Worksheet, _
                                ByVal isLabelRange As Boolean)
    If r Is Nothing Then Err.Raise vbObjectError + 607, , "Range khong hop le."
    If r.Areas.count <> 1 Then Err.Raise vbObjectError + 608, , "Range phai lien tuc."
    If Not (r.Worksheet Is ws) Then
        Err.Raise vbObjectError + 609, , "Cac Range phai tren cung mot sheet."
    End If
    If isLabelRange Then
        If r.Rows.count > 1 And r.Columns.count > 1 Then
            Err.Raise vbObjectError + 610, , "Nhan cot chi duoc la mot hang hoac mot cot."
        End If
    End If
End Sub
Private Function SK_ReadNumber(ByVal value As Variant, ByVal context As String) As Double
    Dim s As String
    If IsError(value) Then
        Err.Raise vbObjectError + 611, , "Gia tri loi tai " & context
    End If
    If IsEmpty(value) Then Exit Function
    s = Trim$(CStr(value))
    If Len(s) = 0 Then Exit Function
    If Not IsNumeric(value) Then
        Err.Raise vbObjectError + 612, , "Khong phai gia tri so tai " & context & ": " & s
    End If
    On Error GoTo InvalidNumber
    SK_ReadNumber = CDbl(value)
    On Error GoTo 0
    If SK_ReadNumber < 0# Then
        Err.Raise vbObjectError + 613, , "Khong cho phep so am tai " & context
    End If
    Exit Function
InvalidNumber:
    Err.Raise vbObjectError + 614, , "So khong hop le tai " & context & ": " & s
End Function
Private Function SK_FlowShownHeight(ByVal flowValue As Double, ByVal flowScale As Double) As Double
    If flowValue <= 0# Then Exit Function
    SK_FlowShownHeight = flowValue * flowScale
    If SK_FlowShownHeight < SK_MIN_FLOW_H Then SK_FlowShownHeight = SK_MIN_FLOW_H
End Function

Private Sub SK_SumShownHeights(ByRef data As TSankeyData, ByVal flowScale As Double, _
                               ByRef inHeight() As Double, ByRef outHeight() As Double)
    Dim g As Long, i As Long, j As Long
    Dim flowHeight As Double

    ReDim inHeight(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim outHeight(1 To data.StageCount, 1 To data.MaxNodeCount)
    For g = 1 To data.StageCount - 1
        For i = 1 To data.count(g)
            For j = 1 To data.count(g + 1)
                If data.Flow(g, i, j) > 0# Then
                    flowHeight = SK_FlowShownHeight(data.Flow(g, i, j), flowScale)
                    outHeight(g, i) = outHeight(g, i) + flowHeight
                    inHeight(g + 1, j) = inHeight(g + 1, j) + flowHeight
                End If
            Next j
        Next i
    Next g
End Sub

Private Function SK_StackHeight(ByRef data As TSankeyData, _
                                 ByRef inHeight() As Double, _
                                 ByRef outHeight() As Double) As Double
    Dim st As Long, i As Long, activeGaps As Long
    Dim nodeHeight As Double, columnHeight As Double

    For st = 1 To data.StageCount
        activeGaps = data.ActiveCount(st) - 1
        If activeGaps < 0 Then activeGaps = 0
        columnHeight = activeGaps * SK_GAP_NODE
        For i = 1 To data.count(st)
            If data.Active(st, i) Then
                nodeHeight = inHeight(st, i)
                If outHeight(st, i) > nodeHeight Then nodeHeight = outHeight(st, i)
                If nodeHeight < SK_MIN_NODE_H Then nodeHeight = SK_MIN_NODE_H
                columnHeight = columnHeight + nodeHeight
            End If
        Next i
        If columnHeight > SK_StackHeight Then SK_StackHeight = columnHeight
    Next st
End Function

Private Sub SK_MakeLayout(ByRef data As TSankeyData, ByRef lay As TSankeyLayout)
    Dim st As Long, i As Long, it As Long, activeGaps As Long
    Dim scaleLow As Double, scaleHigh As Double, scaleTrial As Double
    Dim worstHeight As Double, sumH As Double, nodeH As Double, gap As Double, curY As Double
    Dim requiredHeight As Double
    Dim inTrial() As Double, outTrial() As Double

    ReDim lay.NodeWidth(1 To data.StageCount)
    ReDim lay.x(1 To data.StageCount)
    ReDim lay.nodeHeight(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim lay.NodeY(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim lay.InY(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim lay.OutY(1 To data.StageCount, 1 To data.MaxNodeCount)

    lay.StartX = data.InputRight + SK_MARGIN_X
    lay.TopY = data.InputTop + 28#
    If lay.TopY < 34# Then lay.TopY = 34#
    lay.x(1) = lay.StartX
    For st = 1 To data.StageCount
        If st = 1 Or st = data.StageCount Then
            lay.NodeWidth(st) = SK_NODE_W
        Else
            lay.NodeWidth(st) = SK_NODE_W_MID
        End If
        If st > 1 Then
            lay.x(st) = lay.x(st - 1) + lay.NodeWidth(st - 1) + SK_SPAN_COL
        End If
    Next st

    lay.ChartHeight = SK_CHART_H
    SK_SumShownHeights data, 0#, inTrial, outTrial
    requiredHeight = SK_StackHeight(data, inTrial, outTrial)
    If requiredHeight + 12# > lay.ChartHeight Then lay.ChartHeight = requiredHeight + 12#

    If data.MaxColumnSum <= 0# Then
        Err.Raise vbObjectError + 700, , "Tong luong cot phai lon hon 0."
    End If

    scaleLow = 0#
    scaleHigh = lay.ChartHeight / data.MaxColumnSum
    For it = 1 To 60
        scaleTrial = (scaleLow + scaleHigh) / 2#
        SK_SumShownHeights data, scaleTrial, inTrial, outTrial
        worstHeight = SK_StackHeight(data, inTrial, outTrial)
        If worstHeight <= lay.ChartHeight Then
            scaleLow = scaleTrial
        Else
            scaleHigh = scaleTrial
        End If
    Next it
    lay.flowScale = scaleLow
    If lay.flowScale <= 0# Then
        Err.Raise vbObjectError + 701, , "Ty le Sankey khong hop le."
    End If

    SK_SumShownHeights data, lay.flowScale, inTrial, outTrial
    lay.MaxStackHeight = SK_StackHeight(data, inTrial, outTrial)
    ReDim lay.InShown(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim lay.OutShown(1 To data.StageCount, 1 To data.MaxNodeCount)
    For st = 1 To data.StageCount
        For i = 1 To data.count(st)
            lay.InShown(st, i) = inTrial(st, i)
            lay.OutShown(st, i) = outTrial(st, i)
        Next i
    Next st

    For st = 1 To data.StageCount
        For i = 1 To data.count(st)
            If data.Active(st, i) Then
                nodeH = lay.InShown(st, i)
                If lay.OutShown(st, i) > nodeH Then nodeH = lay.OutShown(st, i)
                If nodeH < SK_MIN_NODE_H Then nodeH = SK_MIN_NODE_H
                lay.nodeHeight(st, i) = nodeH
            End If
        Next i
    Next st

    For st = 1 To data.StageCount
        sumH = 0#
        For i = 1 To data.count(st)
            sumH = sumH + lay.nodeHeight(st, i)
        Next i
        If data.ActiveCount(st) > 1 Then
            gap = (lay.MaxStackHeight - sumH) / CDbl(data.ActiveCount(st) - 1)
        Else
            gap = 0#
        End If
        If data.ActiveCount(st) <= 1 Then
            curY = lay.TopY + (lay.MaxStackHeight - sumH) / 2#
        Else
            curY = lay.TopY
        End If
        For i = 1 To data.count(st)
            If data.Active(st, i) Then
                lay.NodeY(st, i) = curY
                lay.InY(st, i) = curY + _
                    (lay.nodeHeight(st, i) - lay.InShown(st, i)) / 2#
                lay.OutY(st, i) = curY + _
                    (lay.nodeHeight(st, i) - lay.OutShown(st, i)) / 2#
                curY = curY + lay.nodeHeight(st, i) + gap
            End If
        Next i
    Next st
End Sub

Public Sub SK_Generate(ByVal labelRanges As Collection, ByVal matrixRanges As Collection)
    SK_GenerateCore labelRanges, matrixRanges
End Sub

Private Function SK_GenerateCore(ByVal labelRanges As Collection, ByVal matrixRanges As Collection, _
                                 Optional ByVal targetLeft As Double = -1#, _
                                 Optional ByVal targetTop As Double = -1#) As String
    Dim data As TSankeyData
    Dim ws As Worksheet
    Dim lay As TSankeyLayout
    Dim oldScreenUpdating As Boolean, screenChanged As Boolean
    Dim errNumber As Long, errText As String
    Dim prefix As String, group As Shape

    On Error GoTo HandleError
    SK_LoadData labelRanges, matrixRanges, data, ws
    If ws.ProtectDrawingObjects Then
        Err.Raise vbObjectError + 901, , "Sheet dang khoa Shapes. Hay bo Protect Sheet."
    End If
    SK_MakeLayout data, lay
    If targetLeft < 0# Or targetTop < 0# Then SK_AvoidExistingCharts ws, lay

    prefix = SK_NextPrefix(ws)
    oldScreenUpdating = Application.ScreenUpdating
    Application.ScreenUpdating = False
    screenChanged = True

    SK_Render data, lay, ws, prefix
    Set group = ws.Shapes(prefix & "GROUP")
    If targetLeft >= 0# Then group.Left = targetLeft
    If targetTop >= 0# Then group.Top = targetTop
    group.AlternativeText = SK_BuildMetadata(labelRanges, matrixRanges)

    SK_GenerateCore = prefix
    Application.ScreenUpdating = oldScreenUpdating
    screenChanged = False
    Exit Function

HandleError:
    errNumber = Err.Number
    errText = Err.Description
    If screenChanged Then Application.ScreenUpdating = oldScreenUpdating
    If Not ws Is Nothing And Len(prefix) > 0 Then
        On Error Resume Next
        SK_DeleteSankeyByPrefix ws, prefix
        On Error GoTo 0
    End If
    Err.Raise errNumber, "SK_GenerateCore", errText
End Function

Private Function SK_BuildMetadata(ByVal labelRanges As Collection, _
                                  ByVal matrixRanges As Collection) As String
    Dim txt As String, i As Long
    txt = "SKM3|" & CStr(labelRanges.count)
    For i = 1 To labelRanges.count
        txt = txt & "|" & labelRanges(i).Address(False, False)
    Next i
    For i = 1 To matrixRanges.count
        txt = txt & "|" & matrixRanges(i).Address(False, False)
    Next i
    SK_BuildMetadata = txt
End Function

Private Function SK_GetMetadata(ByVal ws As Worksheet, ByVal group As Shape) As String
    Dim meta As String, prefix As String
    meta = group.AlternativeText
    If Left$(meta, 5) = "SKM3|" Or Left$(meta, 5) = "SKM2|" Then
        SK_GetMetadata = meta
        Exit Function
    End If

    prefix = Left$(group.Name, Len(group.Name) - Len("GROUP"))
    On Error Resume Next
    meta = ws.Shapes(prefix & "BTN_UPDATE").AlternativeText
    On Error GoTo 0
    If Left$(meta, 5) = "SKM2|" Then SK_GetMetadata = meta
End Function

Private Sub SK_ReadMetadata(ByVal ws As Worksheet, ByVal meta As String, _
                            ByRef labelRanges As Collection, ByRef matrixRanges As Collection)
    Dim parts() As String, n As Long, p As Long, i As Long
    parts = Split(meta, "|")
    If UBound(parts) < 3 Then Err.Raise vbObjectError + 920, , "Metadata Sankey bi thieu."
    n = CLng(parts(1))
    If n < 2 Then Err.Raise vbObjectError + 921, , "So cot Sankey khong hop le."

    If parts(0) = "SKM3" Then
        p = 2
    ElseIf parts(0) = "SKM2" Then
        p = 3
    Else
        Err.Raise vbObjectError + 922, , "Khong dung dinh dang metadata Sankey."
    End If
    If UBound(parts) <> p + 2 * n - 2 Then
        Err.Raise vbObjectError + 923, , "Metadata khong du nhan va ma tran."
    End If

    Set labelRanges = New Collection
    Set matrixRanges = New Collection
    For i = 1 To n
        labelRanges.Add ws.Range(parts(p))
        p = p + 1
    Next i
    For i = 1 To n - 1
        matrixRanges.Add ws.Range(parts(p))
        p = p + 1
    Next i
End Sub

Private Sub SK_RefreshAll(ByRef updated As Long, ByRef failed As Long, _
                           ByRef skipped As Long, ByRef details As String)
    Dim tasks As Collection, ws As Worksheet, sh As Shape
    Dim id As Variant, parts() As String, i As Long
    Dim meta As String
    Dim errMsg As String

    Set tasks = New Collection
    For i = 1 To ThisWorkbook.Worksheets.count
        Set ws = ThisWorkbook.Worksheets(i)
        For Each sh In ws.Shapes
            If SK_IsSankeyGroupName(sh.Name) Then
                meta = SK_GetMetadata(ws, sh)
                If Len(meta) > 0 Then
                    If Left$(sh.AlternativeText, 5) <> "SKM3|" Then
                        On Error Resume Next
                        sh.AlternativeText = meta
                        On Error GoTo 0
                    End If
                    tasks.Add CStr(i) & "|" & sh.Name
                Else
                    skipped = skipped + 1
                End If
            End If
        Next sh
    Next i

    For Each id In tasks
        parts = Split(CStr(id), "|")
        Set ws = ThisWorkbook.Worksheets(CLng(parts(0)))
        errMsg = ""
        If SK_RefreshOne(ws, parts(1), errMsg) Then
            updated = updated + 1
        Else
            failed = failed + 1
            If Len(details) < 700 Then
                details = details & vbCrLf & ws.Name & " / " & parts(1) & ": " & errMsg
            End If
        End If
    Next id
    SK_CleanOldButtons
End Sub

Private Function SK_RefreshOne(ByVal ws As Worksheet, ByVal groupName As String, _
                               ByRef errorText As String) As Boolean
    Dim oldGroup As Shape
    Dim labelRanges As Collection, matrixRanges As Collection
    Dim metadata As String, oldPrefix As String, newPrefix As String
    Dim oldLeft As Double, oldTop As Double

    On Error GoTo failed
    Set oldGroup = ws.Shapes(groupName)
    metadata = SK_GetMetadata(ws, oldGroup)
    If Len(metadata) = 0 Then Err.Raise vbObjectError + 925, , "Khong tim thay Range da luu."
    SK_ReadMetadata ws, metadata, labelRanges, matrixRanges
    oldPrefix = Left$(groupName, Len(groupName) - Len("GROUP"))
    oldLeft = oldGroup.Left
    oldTop = oldGroup.Top

    newPrefix = SK_GenerateCore(labelRanges, matrixRanges, oldLeft, oldTop)
    SK_DeleteSankeyByPrefix ws, oldPrefix
    SK_RefreshOne = True
    Exit Function

failed:
    errorText = Err.Description
End Function

Private Function SK_IsSankeyGroupName(ByVal nm As String) As Boolean
    SK_IsSankeyGroupName = (Left$(nm, 4) = "SKC_" And _
                            Right$(nm, 6) = "_GROUP")
End Function

Private Sub SK_CleanOldButtons()
    Dim ws As Worksheet, sh As Shape, i As Long, nm As String, prefix As String
    For Each ws In ThisWorkbook.Worksheets
        For i = ws.Shapes.count To 1 Step -1
            Set sh = ws.Shapes(i)
            nm = sh.Name
            If Left$(nm, 4) = "SKC_" And Right$(nm, 10) = "BTN_UPDATE" Then
                prefix = Left$(nm, Len(nm) - Len("BTN_UPDATE"))
                If Not SK_ShapeExists(ws, prefix & "GROUP") Then
                    sh.Delete
                ElseIf Left$(ws.Shapes(prefix & "GROUP").AlternativeText, 5) = "SKM3|" Or _
                       Left$(ws.Shapes(prefix & "GROUP").AlternativeText, 5) = "SKM2|" Then
                    sh.Delete
                End If
            End If
        Next i
    Next ws
End Sub

Private Sub SK_RefreshSummary(ByVal updated As Long, ByVal failed As Long, _
                              ByVal skipped As Long, ByVal details As String, _
                              ByVal created As Boolean)
    Dim msg As String
    If created Then msg = "Da tao Sankey moi." & vbCrLf
    msg = msg & "Da cap nhat: " & updated & " Sankey." & vbCrLf & _
                "Cap nhat loi: " & failed & "."
    If skipped > 0 Then
        msg = msg & vbCrLf & "Khong co thong tin Range: " & skipped & _
              " Sankey cu (giu nguyen)."
    End If
    If Len(details) > 0 Then msg = msg & vbCrLf & details
    MsgBox msg, IIf(failed > 0 Or skipped > 0, vbExclamation, vbInformation), "Sankey"
End Sub

Private Sub SK_AvoidExistingCharts(ByVal ws As Worksheet, ByRef lay As TSankeyLayout)
    Dim sh As Shape, rightEdge As Double, offsetX As Double
    Dim st As Long, nm As String

    rightEdge = lay.x(1) - SK_MARGIN_X - 60#
    For Each sh In ws.Shapes
        nm = sh.Name
        If (Left$(nm, 4) = "SKC_" And Right$(nm, 6) = "_GROUP") Or nm = "SK_GROUP" Then
            If sh.Left + sh.Width > rightEdge Then rightEdge = sh.Left + sh.Width
        End If
    Next sh
    offsetX = rightEdge + SK_MARGIN_X + 60# - lay.x(1)
    If offsetX > 0# Then
        For st = 1 To UBound(lay.x)
            lay.x(st) = lay.x(st) + offsetX
        Next st
    End If
End Sub


Private Function SK_ShapeExists(ByVal ws As Worksheet, ByVal shapeName As String) As Boolean
    Dim sh As Shape
    On Error Resume Next
    Set sh = ws.Shapes(shapeName)
    On Error GoTo 0
    SK_ShapeExists = Not sh Is Nothing
End Function

Private Sub SK_DeleteSankeyByPrefix(ByVal ws As Worksheet, ByVal prefix As String)
    Dim i As Long
    For i = ws.Shapes.count To 1 Step -1
        If Left$(ws.Shapes(i).Name, Len(prefix)) = prefix Then
            ws.Shapes(i).Delete
        End If
    Next i
End Sub

Private Sub SK_Render(ByRef data As TSankeyData, ByRef lay As TSankeyLayout, _
                      ByVal ws As Worksheet, ByVal prefix As String)
    Dim g As Long, i As Long, j As Long, st As Long
    Dim fTop() As Double, fEnd() As Double
    Dim inPointer() As Double, outPointer() As Double
    Dim lx() As Double, ly() As Double
    Dim ltxt() As String, lclr() As Long, lnm() As String
    Dim nLbl As Long, labelWidth As Double
    Dim x1 As Double, x2 As Double, cx As Double, t As Double, yTop As Double
    Dim c As Long, flowHeight As Double, valueBoxH As Double
    Dim chartWidth As Double, legX As Double, legY As Double, itemW As Double, legendRight As Double
    Dim minX As Double, maxX As Double, minY As Double, maxY As Double
    Dim bg As Shape, group As Shape

    ReDim inPointer(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim outPointer(1 To data.StageCount, 1 To data.MaxNodeCount)
    ReDim fTop(1 To data.StageCount - 1, 1 To data.MaxNodeCount, 1 To data.MaxNodeCount)
    ReDim fEnd(1 To data.StageCount - 1, 1 To data.MaxNodeCount, 1 To data.MaxNodeCount)

    For st = 1 To data.StageCount
        For i = 1 To data.count(st)
            inPointer(st, i) = lay.InY(st, i)
            outPointer(st, i) = lay.OutY(st, i)
        Next i
    Next st

    For g = 1 To data.StageCount - 1
        x1 = lay.x(g) + lay.NodeWidth(g)
        x2 = lay.x(g + 1)
        For i = 1 To data.count(g)
            For j = 1 To data.count(g + 1)
                If data.Flow(g, i, j) > 0# Then
                    fTop(g, i, j) = outPointer(g, i)
                    fEnd(g, i, j) = inPointer(g + 1, j)
                    flowHeight = SK_FlowShownHeight(data.Flow(g, i, j), lay.flowScale)
                    c = SK_FlowColor(g, i, j, data.StageCount, data.color)
                    SK_DrawRibbon ws, x1, x2, _
                        outPointer(g, i), outPointer(g, i) + flowHeight, _
                        inPointer(g + 1, j), inPointer(g + 1, j) + flowHeight, _
                        c, prefix & "F" & g & "_" & i & "_" & j
                    outPointer(g, i) = outPointer(g, i) + flowHeight
                    inPointer(g + 1, j) = inPointer(g + 1, j) + flowHeight
                End If
            Next j
        Next i
    Next g

    For g = 1 To data.StageCount - 1
        ReDim lx(1 To data.count(g) * data.count(g + 1))
        ReDim ly(1 To data.count(g) * data.count(g + 1))
        ReDim ltxt(1 To data.count(g) * data.count(g + 1))
        ReDim lclr(1 To data.count(g) * data.count(g + 1))
        ReDim lnm(1 To data.count(g) * data.count(g + 1))
        nLbl = 0
        x1 = lay.x(g) + lay.NodeWidth(g)
        x2 = lay.x(g + 1)
        For j = 1 To data.count(g + 1)
            For i = 1 To data.count(g)
                If data.Flow(g, i, j) > 0# Then
                    c = SK_DarkenColor(SK_FlowColor(g, i, j, data.StageCount, data.color), 0.48)
                    labelWidth = SK_LabelWidth(SK_FormatNumber(data.Flow(g, i, j)))
                    If data.StageCount = 2 Then
                        cx = (x1 + x2) / 2#
                    ElseIf g + 1 < data.StageCount Then
                        cx = x2 - 4# - labelWidth / 2#
                    Else
                        cx = x1 + 4# + labelWidth / 2#
                    End If
                    t = (cx - x1) / (x2 - x1)
                    If t < 0# Then t = 0#
                    If t > 1# Then t = 1#
                    yTop = SK_SmoothY(fTop(g, i, j), fEnd(g, i, j), t)
                    SK_PushLabel nLbl, lx, ly, ltxt, lclr, lnm, cx, _
                        yTop + SK_FlowShownHeight(data.Flow(g, i, j), lay.flowScale) / 2#, _
                        SK_FormatNumber(data.Flow(g, i, j)), c, _
                        prefix & "V" & g & "_" & i & "_" & j
                End If
            Next i
        Next j
        SK_DrawPositionedLabels ws, nLbl, lx, ly, ltxt, lclr, lnm, _
                                lay.TopY - 52#, lay.TopY + lay.MaxStackHeight + 18#
    Next g

    For st = 1 To data.StageCount
        For i = 1 To data.count(st)
            If data.Active(st, i) Then
                valueBoxH = SK_LABEL_H
                If lay.nodeHeight(st, i) - 1# < valueBoxH Then _
                    valueBoxH = lay.nodeHeight(st, i) - 1#
                If st = 1 Or st = data.StageCount Then
                    SK_DrawNode ws, lay.x(st), lay.NodeY(st, i), _
                        lay.NodeWidth(st), lay.nodeHeight(st, i), _
                        data.color(st, i), prefix & "N" & st & "_" & i
                    SK_DrawText ws, lay.x(st) + 2#, _
                        lay.NodeY(st, i) + lay.nodeHeight(st, i) / 2# - valueBoxH / 2#, _
                        lay.NodeWidth(st) - 4#, valueBoxH, _
                        SK_FormatNumber(data.NodeValue(st, i)), SK_NODE_VALUE_FONT, True, _
                        RGB(255, 255, 255), prefix & "NV" & st & "_" & i, xlCenter
                    SK_DrawText ws, lay.x(st) - 50#, lay.NodeY(st, i) - SK_NODE_TITLE_H - 2#, _
                        lay.NodeWidth(st) + 100#, SK_NODE_TITLE_H, data.Label(st, i), _
                        SK_NODE_TITLE_FONT, True, RGB(45, 52, 62), prefix & "NL" & st & "_" & i, _
                        xlCenter, msoAnchorBottom
                Else
                    SK_DrawNode ws, lay.x(st), lay.NodeY(st, i), _
                        lay.NodeWidth(st), lay.nodeHeight(st, i), _
                        RGB(255, 255, 255), prefix & "N" & st & "_" & i
                    With ws.Shapes(prefix & "N" & st & "_" & i).Line
                        .Visible = msoTrue
                        .ForeColor.RGB = RGB(55, 63, 72)
                        .Weight = 1.25
                    End With
                    SK_DrawText ws, lay.x(st) - 25#, lay.NodeY(st, i) - SK_NODE_TITLE_H - 2#, _
                        lay.NodeWidth(st) + 50#, SK_NODE_TITLE_H, data.Label(st, i), _
                        SK_NODE_TITLE_FONT, True, RGB(45, 52, 62), prefix & "NL" & st & "_" & i, _
                        xlCenter, msoAnchorBottom
                    SK_DrawText ws, lay.x(st) + 2#, _
                        lay.NodeY(st, i) + lay.nodeHeight(st, i) / 2# - valueBoxH / 2#, _
                        lay.NodeWidth(st) - 4#, valueBoxH, _
                        SK_FormatNumber(data.NodeValue(st, i)), SK_NODE_VALUE_FONT, True, _
                        RGB(35, 35, 35), prefix & "NV" & st & "_" & i, xlCenter
                End If
            End If
        Next i
    Next st

    chartWidth = (lay.x(data.StageCount) + lay.NodeWidth(data.StageCount)) - lay.x(1)
    legX = lay.x(1)
    legY = lay.TopY + lay.MaxStackHeight + SK_LEGEND_OFFSET
    legendRight = lay.x(data.StageCount) + lay.NodeWidth(data.StageCount)
    For i = 1 To data.count(1)
        If data.Active(1, i) Then
            itemW = SK_LegendWidth(data.Label(1, i))
            If legX + itemW > legendRight And legX > lay.x(1) Then
                legX = lay.x(1)
                legY = legY + SK_LEGEND_H + 5#
            End If
            SK_DrawLegend ws, legX, legY, data.color(1, i), _
                data.Label(1, i), prefix & "LEG1_" & i
            legX = legX + itemW + 12#
        End If
    Next i
    For i = 1 To data.count(data.StageCount)
        If data.Active(data.StageCount, i) Then
            itemW = SK_LegendWidth(data.Label(data.StageCount, i))
            If legX + itemW > legendRight And legX > lay.x(1) Then
                legX = lay.x(1)
                legY = legY + SK_LEGEND_H + 5#
            End If
            SK_DrawLegend ws, legX, legY, data.color(data.StageCount, i), _
                data.Label(data.StageCount, i), prefix & "LEG2_" & i
            legX = legX + itemW + 12#
        End If
    Next i
    minX = lay.x(1) - 60#
    maxX = Application.Max(lay.x(data.StageCount) + lay.NodeWidth(data.StageCount) + 60#, _
                           lay.x(1) + chartWidth + 20#)
    minY = lay.TopY - 100#
    maxY = legY + SK_LEGEND_H + 18#
    Set bg = ws.Shapes.AddShape(msoShapeRoundedRectangle, _
                                 minX, minY, maxX - minX, maxY - minY)
    bg.Name = prefix & "BG"
    bg.Adjustments.Item(1) = 0.015
    bg.Fill.Solid
    bg.Fill.ForeColor.RGB = RGB(255, 255, 255)
    bg.Line.Visible = msoTrue
    bg.Line.ForeColor.RGB = RGB(225, 230, 238)
    bg.Line.Weight = 1#
    bg.ZOrder msoSendToBack

    Set group = SK_GroupCurrent(ws, prefix)
    group.Name = prefix & "GROUP"
End Sub

Private Sub SK_PushLabel(ByRef n As Long, ByRef x() As Double, ByRef y() As Double, _
                         ByRef txt() As String, ByRef clr() As Long, ByRef nm() As String, _
                         ByVal centerX As Double, ByVal centerY As Double, _
                         ByVal val As String, ByVal color As Long, ByVal shapeName As String)
    n = n + 1
    txt(n) = val
    x(n) = centerX - SK_LabelWidth(val) / 2#
    y(n) = centerY
    clr(n) = color
    nm(n) = shapeName
End Sub

Private Function SK_LabelWidth(ByVal txt As String) As Double
    SK_LabelWidth = Len(txt) * (SK_FLOW_VALUE_FONT * 0.7) + 8#
    If SK_LabelWidth < 28# Then SK_LabelWidth = 28#
End Function

Private Sub SK_DrawPositionedLabels(ByVal ws As Worksheet, ByVal n As Long, _
                                ByRef labelX() As Double, ByRef desiredY() As Double, _
                                ByRef labelText() As String, ByRef labelColor() As Long, _
                                ByRef labelName() As String, _
                                ByVal topLimit As Double, ByVal bottomLimit As Double)
    Dim idx() As Long, placed() As Double
    Dim i As Long, j As Long, k As Long, t As Long, attempts As Long
    Dim widthA As Double, widthB As Double, y As Double, clash As Boolean

    If n = 0 Then Exit Sub
    ReDim idx(1 To n)
    ReDim placed(1 To n)
    For i = 1 To n
        idx(i) = i
    Next i
    For i = 2 To n
        t = idx(i)
        j = i - 1
        Do While j >= 1
            If desiredY(idx(j)) <= desiredY(t) Then Exit Do
            idx(j + 1) = idx(j)
            j = j - 1
        Loop
        idx(j + 1) = t
    Next i

    For i = 1 To n
        k = idx(i)
        y = desiredY(k) - SK_FLOW_LABEL_H / 2#
        If y < topLimit Then y = topLimit
        widthA = SK_LabelWidth(labelText(k))
        attempts = 0
        Do
            clash = False
            For j = 1 To i - 1
                t = idx(j)
                widthB = SK_LabelWidth(labelText(t))
                If labelX(k) < labelX(t) + widthB + 3# And _
                   labelX(t) < labelX(k) + widthA + 3# Then
                    If y < placed(j) + SK_FLOW_LABEL_GAP And _
                       y + SK_FLOW_LABEL_H > placed(j) Then
                        y = placed(j) + SK_FLOW_LABEL_GAP
                        clash = True
                    End If
                End If
            Next j
            attempts = attempts + 1
        Loop While clash And attempts < n + 2
        If y > bottomLimit - SK_FLOW_LABEL_H Then _
            y = bottomLimit - SK_FLOW_LABEL_H
        placed(i) = y
    Next i

    For i = 1 To n
        k = idx(i)
        SK_DrawFlowLabel ws, labelX(k), placed(i), labelText(k), labelColor(k), labelName(k)
    Next i
End Sub

Private Sub SK_DrawFlowLabel(ByVal ws As Worksheet, ByVal x As Double, ByVal y As Double, _
                             ByVal txt As String, ByVal fontColor As Long, ByVal nm As String)
    Dim w As Double
    w = SK_LabelWidth(txt)
    SK_DrawText ws, x, y, w, SK_FLOW_LABEL_H, txt, SK_FLOW_VALUE_FONT, True, _
                fontColor, nm, xlCenter
End Sub

Private Sub SK_DrawNode(ByVal ws As Worksheet, ByVal x As Double, ByVal y As Double, _
                    ByVal w As Double, ByVal h As Double, ByVal clr As Long, ByVal nm As String)
    Dim sh As Shape
    Set sh = ws.Shapes.AddShape(msoShapeRectangle, x, y, w, h)
    sh.Name = nm
    sh.Fill.ForeColor.RGB = clr
    sh.Line.ForeColor.RGB = RGB(255, 255, 255)
    sh.Line.Weight = 0.75
End Sub

Private Sub SK_DrawText(ByVal ws As Worksheet, ByVal x As Double, ByVal y As Double, _
                    ByVal w As Double, ByVal h As Double, ByVal txt As String, _
                    ByVal fSize As Double, ByVal isBold As Boolean, ByVal clr As Long, _
                    ByVal nm As String, ByVal align As XlHAlign, _
                    Optional ByVal vAnchor As MsoVerticalAnchor = msoAnchorMiddle)
    Dim sh As Shape
    Set sh = ws.Shapes.AddTextbox(msoTextOrientationHorizontal, x, y, w, h)
    sh.Name = nm
    sh.TextFrame2.TextRange.Text = txt

    With sh.TextFrame2.TextRange.Font
        .Name = "Arial"
        .Size = fSize
        .Bold = isBold
        .Fill.ForeColor.RGB = clr
    End With

    sh.TextFrame2.VerticalAnchor = vAnchor
    sh.TextFrame2.MarginLeft = 0
    sh.TextFrame2.MarginRight = 0
    sh.TextFrame2.MarginTop = 0
    sh.TextFrame2.MarginBottom = 0

    sh.TextFrame2.TextRange.ParagraphFormat.Alignment = _
        IIf(align = xlRight, msoAlignRight, _
        IIf(align = xlCenter, msoAlignCenter, msoAlignLeft))

    sh.Line.Visible = msoFalse
    sh.Fill.Visible = msoFalse
End Sub

Private Function SK_LegendWidth(ByVal caption As String) As Double
    SK_LegendWidth = Len(caption) * SK_LEGEND_FONT * 0.63 + 30#
    If SK_LegendWidth < 78# Then SK_LegendWidth = 78#
End Function

Private Sub SK_DrawLegend(ByVal ws As Worksheet, ByVal x As Double, ByVal y As Double, _
                          ByVal clr As Long, ByVal caption As String, ByVal prefix As String)
    Dim swatch As Shape
    Set swatch = ws.Shapes.AddShape(msoShapeRectangle, x, y + 5#, 16#, 16#)
    swatch.Name = prefix & "_BOX"
    swatch.Fill.ForeColor.RGB = clr
    swatch.Line.Visible = msoFalse

    SK_DrawText ws, x + 24#, y, SK_LegendWidth(caption) - 24#, SK_LEGEND_H, _
                caption, SK_LEGEND_FONT, False, RGB(75, 82, 90), _
                prefix & "_TEXT", xlLeft
End Sub

Private Sub SK_DrawRibbon(ByVal ws As Worksheet, ByVal x1 As Double, ByVal x2 As Double, _
                          ByVal y1t As Double, ByVal y1b As Double, _
                          ByVal y2t As Double, ByVal y2b As Double, _
                          ByVal clr As Long, ByVal nm As String)
    Dim fb As FreeformBuilder, sh As Shape
    Dim k As Long, t As Double, x As Double
    Set fb = ws.Shapes.BuildFreeform(msoEditingAuto, x1, y1t)
    For k = 1 To SK_CURVE_STEPS
        t = k / SK_CURVE_STEPS
        x = x1 + (x2 - x1) * t
        fb.AddNodes msoSegmentLine, msoEditingAuto, x, SK_SmoothY(y1t, y2t, t)
    Next k
    For k = SK_CURVE_STEPS To 0 Step -1
        t = k / SK_CURVE_STEPS
        x = x1 + (x2 - x1) * t
        fb.AddNodes msoSegmentLine, msoEditingAuto, x, SK_SmoothY(y1b, y2b, t)
    Next k
    fb.AddNodes msoSegmentLine, msoEditingAuto, x1, y1t
    Set sh = fb.ConvertToShape
    SK_StyleRibbon sh, clr, nm, 0.28
End Sub

Private Sub SK_StyleRibbon(ByVal sh As Shape, ByVal clr As Long, _
                           ByVal nm As String, ByVal trans As Double)
    sh.Name = nm
    sh.Fill.Solid
    sh.Fill.ForeColor.RGB = clr
    sh.Fill.Transparency = trans
    sh.Line.Visible = msoFalse
End Sub

Private Function SK_NextPrefix(ByVal ws As Worksheet) As String
    Dim serial As Long, candidate As String
    Dim sh As Shape, exists As Boolean

    serial = ws.Shapes.count + 1
    Do
        candidate = "SKC_" & CStr(serial) & "_"
        exists = False
        For Each sh In ws.Shapes
            If Left$(sh.Name, Len(candidate)) = candidate Then
                exists = True
                Exit For
            End If
        Next sh
        If Not exists Then Exit Do
        serial = serial + 1
    Loop
    SK_NextPrefix = candidate
End Function

Private Function SK_GroupCurrent(ByVal ws As Worksheet, ByVal prefix As String) As Shape
    Dim sh As Shape, names() As Variant
    Dim count As Long, i As Long, prefixLength As Long

    prefixLength = Len(prefix)
    For Each sh In ws.Shapes
        If Left$(sh.Name, prefixLength) = prefix Then count = count + 1
    Next sh
    If count < 2 Then Err.Raise vbObjectError + 801, , "Khong du Shape de nhom Sankey."

    ReDim names(1 To count)
    For Each sh In ws.Shapes
        If Left$(sh.Name, prefixLength) = prefix Then
            i = i + 1
            names(i) = sh.Name
        End If
    Next sh
    Set SK_GroupCurrent = ws.Shapes.Range(names).group
End Function

Private Sub SK_AssignPaletteColors(ByRef data As TSankeyData)
    Dim st As Long, i As Long, idx As Long
    For st = 1 To data.StageCount
        idx = 0
        For i = 1 To data.count(st)
            If data.Active(st, i) Then
                idx = idx + 1
                If st = 1 Then
                    data.color(st, i) = SK_SourceColor(idx)
                ElseIf st = data.StageCount Then
                    data.color(st, i) = SK_EndColor(idx)
                Else
                    data.color(st, i) = SK_MidStageColor(st, idx)
                End If
            End If
        Next i
    Next st
End Sub

Private Function SK_SourceColor(ByVal idx As Long) As Long
    Dim palette As Variant
    palette = Array(RGB(47, 128, 237), RGB(242, 99, 82), _
                    RGB(242, 190, 45), RGB(155, 89, 182), _
                    RGB(26, 188, 156), RGB(230, 126, 34), _
                    RGB(52, 152, 219), RGB(233, 30, 99), _
                    RGB(0, 137, 123), RGB(121, 85, 72), _
                    RGB(92, 107, 192), RGB(96, 125, 139))
    SK_SourceColor = CLng(palette((idx - 1) Mod (UBound(palette) + 1)))
End Function

Private Function SK_EndColor(ByVal idx As Long) As Long
    Dim palette As Variant
    palette = Array(RGB(76, 175, 110), RGB(145, 153, 163), _
                    RGB(239, 83, 80), RGB(66, 165, 245), _
                    RGB(171, 71, 188), RGB(255, 167, 38), _
                    RGB(0, 137, 123), RGB(121, 85, 72), _
                    RGB(92, 107, 192), RGB(233, 30, 99), _
                    RGB(47, 128, 237), RGB(242, 190, 45))
    SK_EndColor = CLng(palette((idx - 1) Mod (UBound(palette) + 1)))
End Function

Private Function SK_FlowColor(ByVal g As Long, ByVal i As Long, ByVal j As Long, _
                           ByVal nStage As Long, ByRef colNode() As Long) As Long
    If g = 1 Then
        SK_FlowColor = colNode(1, i)
    ElseIf g + 1 = nStage Then
        SK_FlowColor = colNode(nStage, j)
    Else
        SK_FlowColor = colNode(g, i)
    End If
End Function

Private Function SK_MidStageColor(ByVal st As Long, ByVal idx As Long) As Long
    Dim palette(1 To 16) As Long
    palette(1) = RGB(120, 144, 180)
    palette(2) = RGB(84, 130, 53)
    palette(3) = RGB(192, 80, 77)
    palette(4) = RGB(79, 129, 189)
    palette(5) = RGB(128, 100, 162)
    palette(6) = RGB(75, 172, 198)
    palette(7) = RGB(247, 150, 70)
    palette(8) = RGB(155, 187, 89)
    palette(9) = RGB(146, 208, 80)
    palette(10) = RGB(54, 96, 146)
    palette(11) = RGB(227, 108, 10)
    palette(12) = RGB(49, 133, 156)
    palette(13) = RGB(96, 73, 122)
    palette(14) = RGB(118, 146, 60)
    palette(15) = RGB(149, 55, 53)
    palette(16) = RGB(31, 73, 125)
    SK_MidStageColor = palette((((st - 2) * 4) + idx - 1) Mod 16 + 1)
End Function

Private Function SK_DarkenColor(ByVal clr As Long, ByVal factor As Double) As Long
    Dim r As Long, g As Long, b As Long
    r = clr Mod 256
    g = (clr \ 256) Mod 256
    b = (clr \ 65536) Mod 256
    SK_DarkenColor = RGB(CLng(r * factor), CLng(g * factor), CLng(b * factor))
End Function

Private Function SK_FormatNumber(ByVal value As Double) As String
    Dim result As String, whole As String, fraction As String
    Dim grouped As String, pos As Long, i As Long
    If value <> 0# And Abs(value) < 0.00000001 Then
        result = Format$(value, "0.###E+00")
        SK_FormatNumber = Replace(result, ".", ",")
        Exit Function
    ElseIf value <> 0# And Abs(value) < 0.01 Then
        result = Format$(value, "0.########")
    Else
        result = Format$(value, "0.##")
    End If
    result = Replace(result, ".", ",")
    pos = InStr(result, ",")
    If pos > 0 Then
        whole = Left$(result, pos - 1)
        fraction = Mid$(result, pos + 1)
    Else
        whole = result
    End If
    For i = 1 To Len(whole)
        If i > 1 And (Len(whole) - i + 1) Mod 3 = 0 Then
            If Mid$(whole, i - 1, 1) <> "-" Then grouped = grouped & "."
        End If
        grouped = grouped & Mid$(whole, i, 1)
    Next i
    If Len(fraction) > 0 Then grouped = grouped & "," & fraction
    SK_FormatNumber = grouped
End Function

Private Function SK_SmoothY(ByVal y0 As Double, ByVal y1 As Double, ByVal t As Double) As Double
    SK_SmoothY = y0 + (y1 - y0) * t * t * (3# - 2# * t)
End Function
