#!/usr/bin/env python3
"""Illustrate a static fork/join layout and a rectangle query."""
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle as Patch
from matplotlib.lines import Line2D
import c2_domains as d
from c2_paths import long_diamond
from c2_regions import RegionMap,Rectangle

ROOT=Path(__file__).resolve().parents[1]


def main():
    instance,seed,_=long_diamond(8)
    mapping=RegionMap(instance,index=d.GraphIndex(instance))
    rectangle=Rectangle(6,11,0,1);selected=set(mapping.query(rectangle).core)
    fig,ax=plt.subplots(figsize=(11,3.6))
    ax.add_patch(Patch((5.65,-.32),5.7,1.64,facecolor='#e7f1ff',edgecolor='#3269ad',lw=1.5,zorder=0))
    for u,v in sorted({(a,b) for a,b,_ in instance.edges}):
        ax.annotate('',(mapping.x[v],mapping.y[v]),(mapping.x[u],mapping.y[u]),
            arrowprops={'arrowstyle':'->','color':'#9aa6b2','lw':1.1,'shrinkA':8,'shrinkB':8},zorder=1)
    for v,node in enumerate(instance.nodes):
        x,y=mapping.x[v],mapping.y[v]
        ax.scatter(x,y,s=95,c='#edaa43' if v in selected else '#d3d9df',
                   edgecolors='#263b50',linewidths=.8,marker='s' if node.operation=='mul' else 'o',zorder=3)
        ax.text(x,y-.19,str(v),ha='center',va='top',fontsize=8,color='#263b50')
        if seed['vertices'][v][0]>=0:
            ax.scatter(x,y,s=205,facecolors='none',edgecolors='#bd3e46',linewidths=1.5,zorder=4)
            ax.text(x,y+.18,'BS',ha='center',va='bottom',fontsize=8,color='#a92832')
    ax.set(xlim=(-.6,12.6),ylim=(-.55,1.7),xlabel='Node depth (assigned once)',ylabel='Lane')
    ax.set_yticks([0,1]);ax.set_xticks(range(13));ax.grid(axis='x',color='#e5e9ef',lw=.6,zorder=-1)
    ax.set_title('Static DAG coordinates: choose a rectangle, then optimize its nodes',loc='left',pad=15)
    ax.text(8.5,1.48,'rectangle: x = 6..11, lanes = 0..1',ha='center',fontsize=9,color='#3269ad')
    handles=[Line2D([],[],marker='o',ls='',markerfacecolor='#edaa43',markeredgecolor='#263b50',label='Selected core'),
             Line2D([],[],marker='o',ls='',markerfacecolor='#d3d9df',markeredgecolor='#263b50',label='Outside'),
             Line2D([],[],marker='o',ls='',markerfacecolor='none',markeredgecolor='#bd3e46',label='Current bootstrap')]
    fig.legend(handles=handles,loc='lower center',bbox_to_anchor=(.5,.055),ncol=3,frameon=False,fontsize=9)
    fig.text(.5,.025,'No BFS expansion during core selection. External boundary constraints are checked separately.',
             ha='center',fontsize=8.5,color='#536276')
    fig.subplots_adjust(left=.07,right=.99,top=.8,bottom=.28)
    folder=ROOT/'results/regions-2026-11-01';folder.mkdir(parents=True,exist_ok=True)
    fig.savefig(folder/'rectangle-layout.png',dpi=160)
    fig.savefig(folder/'rectangle-layout.svg')
    print(folder/'rectangle-layout.png')


if __name__=='__main__':main()
