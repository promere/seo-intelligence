import { useEffect, useRef } from "react";
import { init, use, type EChartsCoreOption } from "echarts/core";
import { BarChart, LineChart, PieChart, ScatterChart, HeatmapChart } from "echarts/charts";
import { AriaComponent, DataZoomComponent, GridComponent, LegendComponent, TooltipComponent, VisualMapComponent, MarkLineComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";

use([BarChart, LineChart, PieChart, ScatterChart, HeatmapChart, AriaComponent, DataZoomComponent, GridComponent, LegendComponent, TooltipComponent, VisualMapComponent, MarkLineComponent, CanvasRenderer]);

export default function Chart({ option, label, onPointClick }: { option: EChartsCoreOption; label: string; onPointClick?: (index: number, series: number) => void }) {
  const node = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!node.current) return;
    const element = node.current;
    let active = true;
    let chart: ReturnType<typeof init> | undefined;
    const resize = new ResizeObserver(() => chart?.resize());
    function mount() {
      if (!active) return;
      chart = init(element);
      chart.setOption({ aria: { enabled: true, label: { description: label } }, ...option });
      if (onPointClick) chart.on("click", "series", event => onPointClick(event.dataIndex, event.seriesIndex ?? 0));
      resize.observe(element);
    }
    const series = Array.isArray(option.series) ? option.series : [option.series];
    if (series.some(item => item?.type === "graph" || item?.type === "treemap")) {
      void import("./ChartSpecialized").then(mount);
    } else {
      mount();
    }
    return () => { active = false; resize.disconnect(); chart?.dispose(); };
  }, [label, option, onPointClick]);
  return <div role="img" aria-label={label} className="chart" ref={node} />;
}
