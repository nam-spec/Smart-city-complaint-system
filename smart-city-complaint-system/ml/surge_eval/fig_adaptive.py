import os
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, pandas as pd, numpy as np
HERE=os.path.dirname(os.path.abspath(__file__))
df=pd.read_csv(os.path.join(HERE,"results","adaptive_attacks.csv"))
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
plt.rcParams.update({"font.size": 10, "axes.edgecolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
  "axes.grid": True, "grid.color": GRID, "axes.spines.top": False, "axes.spines.right": False,
  "savefig.dpi": 300, "savefig.bbox": "tight", "legend.frameon": False})
order=["burst_10min","spread_ring2_10min","drip_60min","drip_120min"]
lab=["Burst\n1 cell\n10 min","Spread\n19 cells\n10 min","Drip\n1 cell\n60 min","Drip\n1 cell\n120 min"]
fig,axes=plt.subplots(1,2,figsize=(9,3.3),sharey=True)
for ax,gate in zip(axes,[0.0,0.9]):
    d=df[(df.m_fake==15)&(df.gate_recall==gate)].groupby("strategy")[["success_10min","success_multiscale"]].mean().reindex(order)*100
    x=np.arange(len(order)); w=0.38
    ax.bar(x-w/2-0.01,d.success_10min,w,color="#eb6834",label="10-min detector")
    ax.bar(x+w/2+0.01,d.success_multiscale,w,color="#2a78d6",label="Multi-scale detector")
    ax.set_xticks(x); ax.set_xticklabels(lab,fontsize=8)
    ax.set_title(f"15 fake complaints, gate recall {int(gate*100)}%",fontsize=10)
axes[0].set_ylabel("Attacks that trigger an alarm (%)"); axes[0].set_ylim(0,105); axes[1].legend(fontsize=8,loc="upper right")
fig.savefig(os.path.join(HERE,"figures","fig4_adaptive_attacks.png")); print("ok")
